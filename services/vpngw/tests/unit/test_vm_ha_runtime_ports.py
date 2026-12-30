from __future__ import annotations

import fcntl
import hashlib
import json
import os
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from tests import observed
from tests import observed as observed_sdk

from nebius_vpngw.agent.vm_ha.models import (
    DigestSet,
    HeartbeatEvidence,
    PeerHeartbeat,
    RepairDisposition,
    ReplayState,
)
from nebius_vpngw.agent.vm_ha.mtls import MTLSSnapshot, PeerLeaf
from nebius_vpngw.agent.vm_ha.runtime import (
    BGPExportState,
    BoundCloudRuntime,
    BoundPeerRuntime,
    CommandResult,
    DataPlaneCommandSet,
    LocalDataPlaneObservation,
    RuntimeStateStore,
    SystemDataPlaneRuntime,
    VMHARuntimePorts,
    _advertised_bgp_prefixes,
    _bgp_export_diagnostic,
    _bgp_export_state,
    _configured_bgp_sessions,
    _configured_bgp_summary_sessions,
    _confirmed_down_bgp_sessions,
    _expected_bgp_exports,
    _live_peer_binding_from_mtls,
    _observed_import_policy_digest,
    _passive_bgp_policy_matches,
    _policy_digest,
    _routing_hygiene_ready,
    runtime_identity_public_status,
    validate_installed_credential_bundle,
)
from nebius_vpngw.agent.vm_ha.runtime import (
    build_runtime_ports as _build_runtime_ports,
)
from nebius_vpngw.agent.vm_ha.store import AtomicGenerationStore
from nebius_vpngw.agent.vm_ha_controller import (
    ActionKind,
    CloudObservation,
    ComputeState,
    ConfiguredRole,
    ControllerAction,
    ControllerCheckpoint,
    ControllerSnapshot,
    DataPlaneMode,
    HAState,
    LocalReadiness,
    RecoverableController,
    VMHAController,
)
from nebius_vpngw.deploy.route_manager import NebiusSDKRouteBackend
from nebius_vpngw.deploy.vm_ha_cloud import (
    AllocationObservation,
    AllocationOwner,
    ClusterCloudObservation,
    ComputeObservation,
    InstanceCloudState,
)
from nebius_vpngw.deploy.vm_ha_routes import (
    AcceptedRouteOperation,
    ManagedRouteKind,
    ManagedRouteOwnership,
    ManagedRouteSnapshot,
    PendingRouteMutation,
    RouteMutation,
    RouteMutationKind,
    RouteMutationPhase,
    RouteOccupancySnapshot,
    RouteReconciliationContext,
    RouteReconciliationReceipt,
    RouteReplacementCompensated,
    RouteRollbackSnapshot,
    RouteTransitionState,
    VerifiedAllocationOwnership,
)
from nebius_vpngw.ipsec_observation import ConfigurationInventory, Inventory
from nebius_vpngw.nebius import observations
from nebius_vpngw.nebius import sdk as sdk_module
from nebius_vpngw.nebius.client import NebiusClient
from nebius_vpngw.nebius.observations import ObservedAllocation, ObservedInstance, ObservedRoute
from nebius_vpngw.schema import VMHAMigrationRouteBinding, VMHARouteTarget, VMHARuntimeBinding


def build_runtime_ports(*args, **kwargs):
    # These adapter tests supply cloud/credential and deployment-admission ports.
    # Receipt publication and rejection are exercised by test_routing_semantics.
    kwargs.setdefault("route_admission", lambda: "a" * 64)
    return _build_runtime_ports(*args, **kwargs)


@dataclass
class MemoryReplayStore:
    values: dict[str, ReplayState] = field(default_factory=dict)

    def load_replay_state(self, peer_node_id: str) -> ReplayState | None:
        return self.values.get(peer_node_id)

    def save_accepted_peer_heartbeat(
        self, peer_node_id: str, heartbeat: PeerHeartbeat, *, replay_state: ReplayState
    ) -> None:
        assert heartbeat.sequence == replay_state.highest_sequence
        self.values[peer_node_id] = replay_state


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ("Idle", BGPExportState.MATCH),
        ("Unknown", BGPExportState.UNKNOWN),
        (None, BGPExportState.UNKNOWN),
        ([], BGPExportState.UNKNOWN),
        ({}, BGPExportState.UNKNOWN),
    ],
)
def test_runtime_treats_malformed_bgp_fsm_state_as_unknown(tmp_path, state, expected):
    peer = "169.254.10.2"
    summary = {"ipv4Unicast": {"peers": {peer: {"state": state}}}}

    def runner(argv, timeout):
        command = Path(argv[0]).name
        if command == "systemctl":
            return CommandResult(0, "active\n")
        if command == "sysctl":
            return CommandResult(0, "0\n")
        if command == "vtysh":
            if argv[-1] == "show bgp summary json":
                return CommandResult(0, json.dumps(summary))
            if argv[-1] == "show bgp ipv4 unicast json":
                return CommandResult(0, '{"routes": {}}')
            if argv[-1] == "show running-config":
                return CommandResult(0, "")
        if command == "ip":
            return CommandResult(0, "[]" if "-j" in argv else "")
        raise AssertionError(argv)

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "state.json",
        guard_path=tmp_path / "guard.json",
        configured_bgp_sessions=(peer,),
        expected_bgp_policy_digest="a" * 64,
        expected_bgp_exports={peer: ()},
        runner=runner,
    )
    observed = runtime.observe()
    assert observed.bgp_export_state is expected
    assert not observed.established_bgp_sessions
    assert not observed.forwarding_enabled
    assert _confirmed_down_bgp_sessions(summary) == (
        frozenset({peer}) if state == "Idle" else frozenset()
    )


def test_peer_runtime_heals_replay_advanced_before_heartbeat_cache(
    tmp_path: Path, monkeypatch
) -> None:
    store = AtomicGenerationStore(tmp_path / "generation-store")
    heartbeat = PeerHeartbeat(
        cluster_id="cluster-a",
        node_id="node-b",
        boot_id="boot-b",
        sequence=7,
        sent_at="2026-08-24T00:00:00Z",
        configured_role="passive",
        observed_owner_id="node-b",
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
    store.save_accepted_peer_heartbeat("node-b", heartbeat, replay_state=ReplayState("boot-b", 7))
    from nebius_vpngw.agent.vm_ha import store as state_store

    write = state_store.atomic_write_json

    def fail_cache_write(path, value):
        if path.name == "accepted-heartbeat.json":
            raise OSError("injected cache publication failure")
        write(path, value)

    with monkeypatch.context() as patch:
        patch.setattr(state_store, "atomic_write_json", fail_cache_write)
        with pytest.raises(OSError, match="injected cache publication failure"):
            store.save_accepted_peer_heartbeat(
                "node-b", replace(heartbeat, sequence=8), replay_state=ReplayState("boot-b", 8)
            )

    replacement = replace(heartbeat, sequence=9)

    class Exchange:
        def receive(self, *, timeout_seconds: float) -> tuple[PeerHeartbeat, ReplayState]:
            assert timeout_seconds == 2.0
            replay = ReplayState("boot-b", 9)
            store.save_accepted_peer_heartbeat("node-b", replacement, replay_state=replay)
            return replacement, replay

        def send(self, _heartbeat: PeerHeartbeat) -> None:
            return None

    runtime = BoundPeerRuntime(  # type: ignore[arg-type]
        Exchange(),
        clock=lambda: 10.0,
        peer_node_id="node-b",
        heartbeat_store=store,
    )

    assert runtime.observe() == (None, None)
    assert runtime.poll(timeout_seconds=2.0) == replacement
    assert runtime.observe() == (replacement, 10.0)
    assert store.load_accepted_peer_heartbeat("node-b") == replacement


class FakeSDK:
    def __init__(self) -> None:
        self.close_calls = 0

    def sync_close(self) -> None:
        self.close_calls += 1


class FakeRouteBackend:
    def __init__(self) -> None:
        self.reconciliation_operation_ids: list[str] = []

    def set_reconciliation_operation_id(self, operation_id: str) -> None:
        self.reconciliation_operation_ids.append(operation_id)

    def verify_target(self, _target: VMHARouteTarget) -> None:
        return None

    def verify_migration_route(self, _binding: object) -> bool:
        return False

    def verify_migration_successor(self, _binding: object, _ownership: object) -> bool:
        return False

    def list_routes(self, *_args: object) -> tuple[object, ...]:
        return ()

    def apply_mutation(self, _mutation: RouteMutation) -> str | None:
        return "route-a"

    def recover_deleted_route(self, _mutation: RouteMutation) -> bool:
        return True

    def recover_created_route(self, _mutation: RouteMutation) -> str | None:
        return None

    def recover_restored_route(self, _mutation: RouteMutation) -> str | None:
        return "route-restored"


def _fake_mtls_snapshot() -> MTLSSnapshot:
    peer = PeerLeaf("node-b", "compute-b", 1, "e" * 64, "f" * 64)
    return MTLSSnapshot(
        cluster_id="cluster-a",
        node_id="node-a",
        compute_id="compute-a",
        epoch=1,
        certificate_fingerprint="d" * 64,
        spki_fingerprint="c" * 64,
        certificate_path=Path("/unused/certificate.pem"),
        private_key_path=Path("/unused/private-key.pem"),
        peers=(peer,),
        current_peer=peer,
        peer_certificate_paths=(Path("/unused/peer.pem"),),
        peer_certificate_pems=(b"unused",),
    )


def test_live_peer_binding_uses_exact_managed_current_peer(tmp_path: Path) -> None:
    binding = VMHARuntimeBinding.model_validate(_runtime_config(tmp_path)["runtime_binding"])
    local = next(item for item in binding.nodes if item.node_id == "node-a")
    peer = next(item for item in binding.nodes if item.node_id == "node-b")
    snapshot = replace(
        _fake_mtls_snapshot(),
        peers=(
            PeerLeaf("node-b", "compute-b", 1, "e" * 64, "f" * 64),
            PeerLeaf("node-b", "compute-b-new", 1, "1" * 64, "2" * 64),
        ),
        current_peer=PeerLeaf("node-b", "compute-b-new", 1, "1" * 64, "2" * 64),
    )

    current = _live_peer_binding_from_mtls(
        snapshot=snapshot,
        binding=binding,
        local=local,
        peer=peer,
    )

    assert current.compute_id == "compute-b-new"
    assert current.model_dump(exclude={"compute_id"}) == peer.model_dump(exclude={"compute_id"})


class FakeDataPlane:
    def __init__(self, **_kwargs: object) -> None:
        self.current = DataPlaneMode.BLOCKED

    def observe(self) -> LocalDataPlaneObservation:
        return LocalDataPlaneObservation(
            service_healthy=True,
            forwarding_enabled=self.current is DataPlaneMode.ACTIVE,
            static_prefixes=frozenset(),
            configured_bgp_sessions=frozenset(),
            established_bgp_sessions=frozenset(),
            learned_bgp_prefixes=frozenset(),
            usable_xfrm_prefixes=frozenset(),
            observed_bgp_policy_digest=hashlib.sha256(b"{}").hexdigest(),
            bgp_export_state=BGPExportState.MATCH,
        )

    def install_guard(self, _action: ControllerAction) -> None:
        self.current = DataPlaneMode.BLOCKED

    def enter_passive(self, _action: ControllerAction) -> None:
        self.current = DataPlaneMode.PASSIVE

    def disable_active(self, _action: ControllerAction) -> None:
        self.current = DataPlaneMode.BLOCKED

    def enable_active(self, _action: ControllerAction) -> None:
        self.current = DataPlaneMode.ACTIVE

    def mode(self) -> DataPlaneMode:
        return self.current


class UnavailableDataPlane(FakeDataPlane):
    def observe(self) -> LocalDataPlaneObservation:
        raise RuntimeError("local FRR is not materialized")


@pytest.mark.parametrize("prefix", ["10.96.0.0/13", "10.96.0.1/13"])
def test_expected_bgp_exports_are_exact_per_connection_and_peer(prefix) -> None:
    config = {
        "gateway": {"local_prefixes": [prefix]},
        "connections": [
            {
                "name": "site-a",
                "bgp": {"advertise_local_prefixes": True},
                "tunnels": [{"inner_remote_ip": "169.254.10.2"}],
            },
            {
                "name": "site-b",
                "bgp": {"advertise_local_prefixes": False},
                "tunnels": [{"inner_remote_ip": "169.254.11.2"}],
            },
        ],
    }
    records = [
        {"connection": "site-a", "remote_prefixes": ["10.10.0.0/24"]},
        {"connection": "site-b", "remote_prefixes": ["10.20.0.0/24"]},
    ]

    assert _expected_bgp_exports(config, records) == {
        "169.254.10.2": frozenset({"10.96.0.0/13"}),
        "169.254.11.2": frozenset(),
    }


@pytest.mark.parametrize("prefix", ["10.96.0.0/13", "10.96.0.1/13"])
def test_static_runtime_accepts_schema_valid_local_prefix(prefix):
    assert (
        _expected_bgp_exports({"gateway": {"local_prefixes": [prefix]}, "connections": []}, [])
        == {}
    )


def test_empty_frr_bgp_summary_is_an_exact_empty_peer_set() -> None:
    assert _configured_bgp_summary_sessions({}) == frozenset()
    assert _configured_bgp_summary_sessions({"unexpected": {}}) is None


@pytest.mark.parametrize("enforced_only", [False, True])
@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_static_cold_readiness_accepts_empty_frr_bgp_summary(
    tmp_path: Path,
    enforced_only: bool,
) -> None:
    config = _runtime_config(tmp_path)
    config["connections"] = [
        {
            "name": "site-a",
            "routing_mode": "static",
            "tunnels": [
                {
                    "name": "static-tunnel",
                    "remote_public_ip": "192.0.2.10",
                    "inner_cidr": "169.254.1.0/30",
                    "inner_local_ip": "169.254.1.1",
                    "inner_remote_ip": "169.254.1.2",
                }
            ],
        }
    ]
    record = {"connection": "site-a", "remote_prefixes": ["10.20.0.0/16"]}
    if enforced_only:
        block = {
            "source_subnets": ["10.96.0.0/13"],
            "destinations": ["0.0.0.0/0", "1.1.1.1/32"],
        }
        record.update(remote_prefixes=block["destinations"], enforced_routing=block)
        config["gateway"] = {"local_prefixes": block["source_subnets"]}
        config["connections"][0].update(
            remote_prefixes=block["destinations"], enforced_routing=block
        )
        config["runtime_binding"]["enforced_sources"] = {
            "site-a": [config["runtime_binding"]["route_targets"][0]["workload_subnet_id"]]
        }
    static_json = json.dumps(
        [record],
        sort_keys=True,
        separators=(",", ":"),
    )
    static_digest = hashlib.sha256(static_json.encode()).hexdigest()
    generation = config["generation"]
    readiness = config["readiness"]
    runtime_binding = config["runtime_binding"]
    assert isinstance(generation, dict)
    assert isinstance(readiness, dict)
    assert isinstance(runtime_binding, dict)
    manifests = generation["logical_manifests"]
    generation_digests = generation["digests"]
    readiness_digests = readiness["digests"]
    assert isinstance(manifests, dict)
    assert isinstance(generation_digests, dict)
    assert isinstance(readiness_digests, dict)
    manifests["static_routes_json"] = static_json
    generation_digests["static_routes"] = static_digest
    readiness_digests["static_routes"] = static_digest
    runtime_binding["static_routes_digest"] = static_digest

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        if argv[0] == "nft":
            return CommandResult(1, "guard absent on cold fixture")
        if argv[0] == DataPlaneCommandSet().systemctl:
            return CommandResult(0, "active" if "show" in argv else "")
        if argv[0] == DataPlaneCommandSet().vtysh:
            if argv[-1] in {"show bgp summary json", "show bgp ipv4 unicast json"}:
                return CommandResult(0, "{}")
            if argv[-1] == "show running-config":
                return CommandResult(0, "")
        if argv[0] == DataPlaneCommandSet().ip:
            if tuple(argv[1:]) in {
                ("rule", "show"),
                ("route", "show", "169.254.0.0/16"),
            }:
                return CommandResult(0, "")
            return CommandResult(0, "[]")
        if "--configuration" in argv:
            return CommandResult(0, '{"connections":[],"shared_keys":[]}')
        if argv[0] == DataPlaneCommandSet().swanctl or "nebius_vpngw.ipsec_observation" in argv:
            return CommandResult(
                0, '{"schema":"nebius-vpngw.ipsec-inventory.v1","complete":true,"sas":[]}'
            )
        if argv[0] == DataPlaneCommandSet().sysctl:
            return CommandResult(0, "0\n")
        raise AssertionError(argv)

    def data_plane_factory(**kwargs: object) -> SystemDataPlaneRuntime:
        kwargs["underlay_verifier"] = lambda: True
        return SystemDataPlaneRuntime(
            **kwargs,
            routing_lock_path=tmp_path / "routing.lock",
        )

    ports = build_runtime_ports(
        config,
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        mtls_snapshot_provider=_fake_mtls_snapshot,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=data_plane_factory,
        runner=runner,
    )
    passive = ControllerAction(
        ActionKind.ENTER_PASSIVE,
        "passive-op",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, static_digest, hashlib.sha256(b"[]").hexdigest()),
    )
    ports.data_plane._write_state(passive, DataPlaneMode.PASSIVE)  # type: ignore[attr-defined]

    local = ports.data_plane.observe()
    observed = ports.routes.readiness()

    assert local.configured_bgp_sessions == frozenset()
    if enforced_only:
        assert ports.routes.static_manifest.prefixes == frozenset()
    assert observed.candidate_preparation_required is True
    assert observed.cold_standby_ready is True
    assert observed.transfer_ready is True
    assert observed.promotion_ready is False
    if enforced_only:
        assert set(observed.required_destinations) == {"0.0.0.0/0", "1.1.1.1/32"}
        # A partially materialized connection is not an exactly cold standby,
        # and the default cannot substitute for the explicit finite route.
        ports.data_plane.observe = lambda: replace(
            local, usable_xfrm_prefixes=frozenset({"0.0.0.0/0"})
        )
        partial = ports.routes.readiness()
        assert partial.candidate_preparation_required is True
        assert partial.cold_standby_ready is False
        assert partial.static_ready is False
        assert partial.xfrm_ready is False
        ports.data_plane.observe = lambda: replace(
            local, usable_xfrm_prefixes=frozenset({"0.0.0.0/0", "1.1.1.1/32"})
        )
        prepared = ports.routes.readiness()
        assert prepared.candidate_preparation_required is False
        assert prepared.static_ready is True
        assert prepared.xfrm_ready is True
    # A healthy BGP session never substitutes for Static absence in mixed mode.
    ports.routes.bgp_policies = [{"remote_prefixes": []}]
    for proof in (None, False, True):
        ports.data_plane.observe = lambda proof=proof: replace(
            local,
            static_suspended=proof,
            configured_bgp_sessions=frozenset({"peer"}),
            established_bgp_sessions=frozenset({"peer"}),
            observed_bgp_policy_digest=ports.routes.expected_import_policy_digest,
            established_ike_sa_count=1,
        )
        mixed = ports.routes.readiness()
        assert mixed.bgp_ready
        assert mixed.cold_standby_ready is (proof is True)
    ports.close()


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_bgp_readiness_rejects_empty_frr_bgp_summary(tmp_path: Path) -> None:
    config = _runtime_config(tmp_path)
    bgp_json = json.dumps(
        [{"connection": "site-a", "remote_prefixes": ["10.20.0.0/16"]}],
        sort_keys=True,
        separators=(",", ":"),
    )
    bgp_digest = hashlib.sha256(bgp_json.encode()).hexdigest()
    generation = config["generation"]
    readiness = config["readiness"]
    runtime_binding = config["runtime_binding"]
    assert isinstance(generation, dict)
    assert isinstance(readiness, dict)
    assert isinstance(runtime_binding, dict)
    manifests = generation["logical_manifests"]
    generation_digests = generation["digests"]
    readiness_digests = readiness["digests"]
    assert isinstance(manifests, dict)
    assert isinstance(generation_digests, dict)
    assert isinstance(readiness_digests, dict)
    manifests["bgp_policy_json"] = bgp_json
    generation_digests["bgp_policy"] = bgp_digest
    readiness_digests["bgp_policy"] = bgp_digest
    runtime_binding["bgp_policy_digest"] = bgp_digest
    config["gateway"] = {"local_prefixes": ["10.96.0.0/13"]}
    config["connections"] = [
        {
            "name": "site-a",
            "routing_mode": "bgp",
            "bgp": {"advertise_local_prefixes": True},
            "tunnels": [
                {
                    "name": "tunnel-a",
                    "inner_remote_ip": "169.254.10.2",
                    "ha_role": "active",
                }
            ],
        }
    ]

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        if argv[0] == "nft":
            return CommandResult(1, "guard absent on cold fixture")
        if argv[0] == DataPlaneCommandSet().systemctl:
            return CommandResult(0, "active" if "show" in argv else "")
        if argv[0] == DataPlaneCommandSet().vtysh:
            if argv[-1] in {"show bgp summary json", "show bgp ipv4 unicast json"}:
                return CommandResult(0, "{}")
            if argv[-1] == "show running-config":
                return CommandResult(0, "")
        if argv[0] == DataPlaneCommandSet().ip:
            if tuple(argv[1:]) in {
                ("rule", "show"),
                ("route", "show", "169.254.0.0/16"),
            }:
                return CommandResult(0, "")
            return CommandResult(0, "[]")
        if argv[0] == DataPlaneCommandSet().swanctl or "nebius_vpngw.ipsec_observation" in argv:
            return CommandResult(
                0, '{"schema":"nebius-vpngw.ipsec-inventory.v1","complete":true,"sas":[]}'
            )
        if argv[0] == DataPlaneCommandSet().sysctl:
            return CommandResult(0, "0\n")
        raise AssertionError(argv)

    def data_plane_factory(**kwargs: object) -> SystemDataPlaneRuntime:
        kwargs["underlay_verifier"] = lambda: True
        return SystemDataPlaneRuntime(
            **kwargs,
            routing_lock_path=tmp_path / "routing.lock",
        )

    ports = build_runtime_ports(
        config,
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        mtls_snapshot_provider=_fake_mtls_snapshot,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=data_plane_factory,
        runner=runner,
    )
    passive = ControllerAction(
        ActionKind.ENTER_PASSIVE,
        "passive-op",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, hashlib.sha256(b"[]").hexdigest(), bgp_digest),
    )
    ports.data_plane._write_state(passive, DataPlaneMode.PASSIVE)  # type: ignore[attr-defined]

    local = ports.data_plane.observe()
    observed = ports.routes.readiness()

    assert local.configured_bgp_sessions == frozenset()
    assert observed.candidate_preparation_required is False
    assert observed.cold_standby_ready is False
    assert observed.bgp_ready is False
    assert observed.transfer_ready is False
    assert observed.promotion_ready is False
    assert "bgp-not-ready" in observed.blocked_reasons
    ports.close()


def test_disabled_tunnels_are_absent_from_runtime_bgp_sessions_and_exports() -> None:
    config = {
        "gateway": {"local_prefixes": ["10.96.0.0/13"]},
        "connections": [
            {
                "name": "site-a",
                "bgp": {"advertise_local_prefixes": True},
                "tunnels": [
                    {"inner_remote_ip": "169.254.10.2", "ha_role": "active"},
                    {"inner_remote_ip": "169.254.11.2", "ha_role": "disable"},
                ],
            }
        ],
    }
    records = [{"connection": "site-a", "remote_prefixes": ["10.10.0.0/24"]}]

    assert _configured_bgp_sessions(config, records) == frozenset({"169.254.10.2"})
    assert _expected_bgp_exports(config, records) == {"169.254.10.2": frozenset({"10.96.0.0/13"})}

    config["connections"][0]["tunnels"] = [
        {"inner_remote_ip": "169.254.11.2", "ha_role": "disable"}
    ]
    assert _configured_bgp_sessions(config, records) == frozenset()
    assert _expected_bgp_exports(config, records) == {}


def test_disabled_only_bgp_policy_still_detects_stale_live_peer(
    tmp_path: Path,
) -> None:
    stale_peer = "169.254.99.2"

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        if argv[-1] == "show bgp summary json":
            return CommandResult(
                0,
                json.dumps({"ipv4Unicast": {"peers": {stale_peer: {"state": "Established"}}}}),
            )
        if argv[-1].endswith("advertised-routes json"):
            return CommandResult(
                0,
                json.dumps(
                    {
                        "advertisedRoutes": {"10.10.0.0/24": {}},
                        "totalPrefixCounter": 1,
                    }
                ),
            )
        raise AssertionError(argv)

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest="c" * 64,
        expected_bgp_exports={},
        bgp_export_observation_required=True,
        runner=runner,
    )

    evidence = runtime._observe_bgp_exports()
    assert evidence is not None
    configured, advertised = evidence
    assert configured == frozenset({stale_peer})
    assert advertised == {stale_peer: frozenset({"10.10.0.0/24"})}
    assert (
        _bgp_export_state(
            runtime.expected_bgp_exports,
            advertised,
            configured_peers=configured,
        )
        is BGPExportState.DRIFT
    )


def test_bgp_export_state_requires_complete_exact_peer_evidence() -> None:
    expected = {"169.254.10.2": frozenset({"10.96.0.0/13"})}

    assert _bgp_export_state(expected, expected) is BGPExportState.MATCH
    assert (
        _bgp_export_state(expected, {"169.254.10.2": frozenset({"10.10.0.0/24"})})
        is BGPExportState.DRIFT
    )
    assert _bgp_export_state(expected, {}) is BGPExportState.UNKNOWN
    assert (
        _bgp_export_state(
            expected,
            expected,
            configured_peers={"169.254.10.2", "169.254.99.2"},
        )
        is BGPExportState.DRIFT
    )
    assert _advertised_bgp_prefixes(
        {
            "advertisedRoutes": {"10.96.0.1/13": {}},
            "totalPrefixCounter": 1,
        }
    ) == frozenset({"10.96.0.0/13"})
    assert _advertised_bgp_prefixes({"totalPrefixCounter": 0}) == frozenset()
    assert _advertised_bgp_prefixes({}) is None
    assert _advertised_bgp_prefixes({"advertisedRoutes": {}, "totalPrefixCounter": 1}) is None


def test_bgp_export_diagnostic_is_aggregate_and_secret_free() -> None:
    expected_peer = "169.254.10.2"
    unexpected_peer = "169.254.99.2"
    expected_prefix = "10.96.0.0/13"
    unexpected_prefix = "10.10.0.0/24"

    diagnostic = _bgp_export_diagnostic(
        {expected_peer: frozenset({expected_prefix})},
        (
            frozenset({expected_peer, unexpected_peer}),
            {expected_peer: frozenset({unexpected_prefix})},
        ),
    )

    assert diagnostic == (
        "expected_peers=1,configured_peers=2,observed_peers=1,missing_configured=0,"
        "unexpected_configured=1,missing_observations=0,unexpected_observations=0,"
        "mismatched_prefix_sets=1,expected_prefixes=1,observed_prefixes=1"
    )
    assert expected_peer not in diagnostic
    assert unexpected_peer not in diagnostic
    assert expected_prefix not in diagnostic
    assert unexpected_prefix not in diagnostic


@pytest.mark.parametrize(
    "running_config",
    (
        "route-map ADVERTISE-NONE permit 10\n neighbor 169.254.10.2 route-map ADVERTISE-NONE out\n",
        "route-map ADVERTISE-NONE deny 10\n neighbor 169.254.10.2 route-map ADVERTISE-ACTIVE out\n",
        "route-map ADVERTISE-NONE deny 10\n"
        "route-map ADVERTISE-NONE permit 20\n"
        " neighbor 169.254.10.2 route-map ADVERTISE-NONE out\n",
    ),
)
def test_passive_bgp_policy_rejects_nonexclusive_or_non_deny_bindings(
    running_config: str,
) -> None:
    assert not _passive_bgp_policy_matches(running_config, ("169.254.10.2",))


def test_runtime_observes_unexpected_live_frr_peers_as_export_drift(
    tmp_path: Path,
) -> None:
    expected_peer = "169.254.10.2"
    unexpected_peer = "169.254.99.2"

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        command = argv[-1]
        if command == "show bgp summary json":
            return CommandResult(
                0,
                json.dumps(
                    {
                        "ipv4Unicast": {
                            "peers": {
                                expected_peer: {"state": "Established"},
                                unexpected_peer: {"state": "Established"},
                            }
                        }
                    }
                ),
            )
        if command.endswith("advertised-routes json"):
            routes = {"10.96.0.0/13": {}} if expected_peer in command else {}
            return CommandResult(
                0,
                json.dumps(
                    {
                        "advertisedRoutes": routes,
                        "totalPrefixCounter": len(routes),
                    }
                ),
            )
        raise AssertionError(argv)

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        configured_bgp_sessions=(expected_peer,),
        expected_bgp_policy_digest="c" * 64,
        expected_bgp_exports={expected_peer: ("10.96.0.0/13",)},
        runner=runner,
    )

    evidence = runtime._observe_bgp_exports()
    assert evidence is not None
    configured, advertised = evidence
    assert configured == frozenset({expected_peer, unexpected_peer})
    assert (
        _bgp_export_state(
            runtime.expected_bgp_exports,
            advertised,
            configured_peers=configured,
        )
        is BGPExportState.DRIFT
    )


def test_active_export_drift_keeps_forwarding_fenced(tmp_path: Path) -> None:
    peer = "169.254.10.2"
    forwarding = "0"
    calls: list[tuple[str, ...]] = []

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        nonlocal forwarding
        calls.append(tuple(argv))
        if argv[-1] == "net.ipv4.ip_forward":
            return CommandResult(0, forwarding)
        if argv[-1].startswith("net.ipv4.ip_forward="):
            forwarding = argv[-1].rsplit("=", 1)[-1]
            return CommandResult(0)
        if argv[0] == DataPlaneCommandSet().vtysh:
            if argv[-1] == "show bgp summary json":
                return CommandResult(
                    0,
                    json.dumps({"ipv4Unicast": {"peers": {peer: {"state": "Established"}}}}),
                )
            if argv[-1].endswith("advertised-routes json"):
                return CommandResult(
                    0,
                    json.dumps({"advertisedRoutes": {}, "totalPrefixCounter": 0}),
                )
        raise AssertionError(argv)

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(peer,),
        expected_bgp_policy_digest="c" * 64,
        expected_bgp_exports={peer: ("10.96.0.0/13",)},
        runner=runner,
        passive_materialization_attempts=1,
        bgp_export_attempts=1,
        active_preparer=lambda: calls.append(("active-preparer",)),
        blocked_preparer=lambda: calls.append(("blocked-preparer",)),
    )

    with pytest.raises(RuntimeError, match="active BGP advertisements are drift"):
        runtime.enable_active(
            ControllerAction(
                ActionKind.ENABLE_ACTIVE,
                "active-op",
                "boot-a",
                "node-a",
                "allocation-a",
                "7",
                "a" * 64,
                DigestSet("a" * 64, "b" * 64, "c" * 64),
            )
        )

    assert forwarding == "0"
    assert not any(command[-1] == "net.ipv4.ip_forward=1" for command in calls)


def test_active_export_verification_and_forwarding_share_routing_lock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    peer = "169.254.10.2"
    forwarding = "0"
    locked = False
    trace: list[str] = []

    def flock(_fd: int, operation: int) -> None:
        nonlocal locked
        if operation == fcntl.LOCK_EX:
            assert not locked
            locked = True
        else:
            assert locked
            locked = False

    monkeypatch.setattr("nebius_vpngw.agent.vm_ha.runtime.fcntl.flock", flock)

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        nonlocal forwarding
        if argv[-1] == "net.ipv4.ip_forward":
            return CommandResult(0, forwarding)
        if argv[-1].startswith("net.ipv4.ip_forward="):
            assert locked
            trace.append("forward")
            forwarding = argv[-1].rsplit("=", 1)[-1]
            return CommandResult(0)
        if argv[0] == DataPlaneCommandSet().vtysh:
            assert locked
            if argv[-1] == "show bgp summary json":
                trace.append("summary")
                return CommandResult(
                    0,
                    json.dumps({"ipv4Unicast": {"peers": {peer: {"state": "Established"}}}}),
                )
            trace.append("advertised-routes")
            return CommandResult(
                0,
                json.dumps(
                    {
                        "advertisedRoutes": {"10.96.0.0/13": {}},
                        "totalPrefixCounter": 1,
                    }
                ),
            )
        raise AssertionError(argv)

    def prepare_active() -> None:
        assert locked
        trace.append("prepare")

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(peer,),
        expected_bgp_policy_digest="c" * 64,
        expected_bgp_exports={peer: ("10.96.0.0/13",)},
        runner=runner,
        passive_materialization_attempts=1,
        bgp_export_attempts=1,
        active_preparer=prepare_active,
    )

    runtime.enable_active(
        ControllerAction(
            ActionKind.ENABLE_ACTIVE,
            "active-op",
            "boot-a",
            "node-a",
            "allocation-a",
            "7",
            "a" * 64,
            DigestSet("a" * 64, "b" * 64, "c" * 64),
        )
    )

    assert trace == ["prepare", "summary", "advertised-routes", "forward"]
    assert forwarding == "1"
    assert not locked


def test_active_export_verification_waits_for_bounded_bgp_convergence(
    tmp_path: Path,
) -> None:
    peer = "169.254.10.2"
    expected_prefix = "10.96.0.0/13"
    forwarding = "0"
    advertised_reads = 0
    forwarding_enables = 0

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        nonlocal advertised_reads, forwarding, forwarding_enables
        if argv[-1] == "net.ipv4.ip_forward":
            return CommandResult(0, forwarding)
        if argv[-1].startswith("net.ipv4.ip_forward="):
            forwarding = argv[-1].rsplit("=", 1)[-1]
            forwarding_enables += forwarding == "1"
            return CommandResult(0)
        if argv[0] == DataPlaneCommandSet().vtysh:
            if argv[-1] == "show bgp summary json":
                return CommandResult(
                    0,
                    json.dumps({"ipv4Unicast": {"peers": {peer: {"state": "Established"}}}}),
                )
            if argv[-1].endswith("advertised-routes json"):
                advertised_reads += 1
                routes = {expected_prefix: {}} if advertised_reads == 3 else {}
                return CommandResult(
                    0,
                    json.dumps(
                        {
                            "advertisedRoutes": routes,
                            "totalPrefixCounter": len(routes),
                        }
                    ),
                )
        raise AssertionError(argv)

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(peer,),
        expected_bgp_policy_digest="c" * 64,
        expected_bgp_exports={peer: (expected_prefix,)},
        runner=runner,
        bgp_export_attempts=3,
        bgp_export_interval=0,
        active_preparer=lambda: None,
    )

    runtime.enable_active(
        ControllerAction(
            ActionKind.ENABLE_ACTIVE,
            "active-op",
            "boot-a",
            "node-a",
            "allocation-a",
            "7",
            "a" * 64,
            DigestSet("a" * 64, "b" * 64, "c" * 64),
        )
    )

    assert advertised_reads == 3
    assert forwarding_enables == 1
    assert forwarding == "1"


def test_passive_export_leak_restores_blocked_authority(tmp_path: Path) -> None:
    peer = "169.254.10.2"
    forwarding = "1"
    frr_active = True

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        nonlocal forwarding, frr_active
        if argv[-1] == "net.ipv4.ip_forward":
            return CommandResult(0, forwarding)
        if argv[-1].startswith("net.ipv4.ip_forward="):
            forwarding = argv[-1].rsplit("=", 1)[-1]
            return CommandResult(0)
        if argv[0] == DataPlaneCommandSet().systemctl:
            if argv[1:] == ("stop", "frr"):
                frr_active = False
                return CommandResult(0)
            if argv[1:] == ("is-active", "--quiet", "frr"):
                return CommandResult(0 if frr_active else 3)
            return CommandResult(0)
        if argv[0] in {DataPlaneCommandSet().python, DataPlaneCommandSet().swanctl}:
            return CommandResult(0)
        if argv[0] == DataPlaneCommandSet().vtysh:
            if argv[-1] == "show bgp summary json":
                return CommandResult(
                    0,
                    json.dumps({"ipv4Unicast": {"peers": {peer: {"state": "Established"}}}}),
                )
            if argv[-1].endswith("advertised-routes json"):
                return CommandResult(
                    0,
                    json.dumps(
                        {
                            "advertisedRoutes": {"10.10.0.0/24": {}},
                            "totalPrefixCounter": 1,
                        }
                    ),
                )
        raise AssertionError(argv)

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(peer,),
        expected_bgp_policy_digest="c" * 64,
        expected_bgp_exports={peer: ("10.96.0.0/13",)},
        runner=runner,
        passive_materialization_attempts=1,
        bgp_export_attempts=1,
    )
    action = ControllerAction(
        ActionKind.ENTER_PASSIVE,
        "passive-op",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )

    with pytest.raises(RuntimeError, match="passive BGP advertisements are drift"):
        runtime.enter_passive(action)

    assert forwarding == "0"
    assert not frr_active
    assert runtime.mode() is DataPlaneMode.BLOCKED


def test_failed_passive_materialization_reproves_empty_exports_before_blocked(
    tmp_path: Path,
) -> None:
    peer = "169.254.10.2"
    forwarding = "1"
    advertised = {"10.96.0.0/13"}
    deny_installs = 0

    def install_deny_all() -> None:
        nonlocal deny_installs, advertised
        deny_installs += 1
        advertised = set()

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        nonlocal forwarding
        if argv[-1] == "net.ipv4.ip_forward":
            return CommandResult(0, forwarding)
        if argv[-1].startswith("net.ipv4.ip_forward="):
            forwarding = argv[-1].rsplit("=", 1)[-1]
            return CommandResult(0)
        if argv[0] == DataPlaneCommandSet().systemctl:
            return CommandResult(0, "active" if "show" in argv else "")
        if argv[0] == DataPlaneCommandSet().python and "nebius_vpngw.ipsec_observation" not in argv:
            return CommandResult(1)
        if argv[0] == DataPlaneCommandSet().swanctl or "nebius_vpngw.ipsec_observation" in argv:
            return CommandResult(0)
        if argv[0] == DataPlaneCommandSet().vtysh:
            if argv[-1] == "show bgp summary json":
                return CommandResult(
                    0,
                    json.dumps({"ipv4Unicast": {"peers": {peer: {"state": "Established"}}}}),
                )
            return CommandResult(
                0,
                json.dumps(
                    {
                        "advertisedRoutes": {prefix: {} for prefix in advertised},
                        "totalPrefixCounter": len(advertised),
                    }
                ),
            )
        raise AssertionError(argv)

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(peer,),
        expected_bgp_policy_digest="c" * 64,
        expected_bgp_exports={peer: ("10.96.0.0/13",)},
        runner=runner,
        blocked_preparer=install_deny_all,
        passive_materialization_attempts=1,
        bgp_export_attempts=1,
    )
    action = ControllerAction(
        ActionKind.ENTER_PASSIVE,
        "passive-op",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )

    with pytest.raises(RuntimeError, match="materialization did not converge"):
        runtime.enter_passive(action)

    assert deny_installs == 2
    assert advertised == set()
    assert forwarding == "0"
    assert runtime.mode() is DataPlaneMode.BLOCKED


def test_passive_materialization_accepts_exact_deny_policy_before_bgp_establishes(
    tmp_path: Path,
) -> None:
    peer = "169.254.10.2"
    forwarding = "1"
    frr_active = True
    commands: list[tuple[str, ...]] = []
    materialization_path = tmp_path / "materialization.json"
    materialization_path.write_text('{"stale":true}\n', encoding="utf-8")

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        nonlocal forwarding, frr_active
        commands.append(argv)
        if argv[-1] == "net.ipv4.ip_forward":
            return CommandResult(0, forwarding)
        if argv[-1].startswith("net.ipv4.ip_forward="):
            forwarding = argv[-1].rsplit("=", 1)[-1]
            return CommandResult(0)
        if argv[0] == DataPlaneCommandSet().systemctl:
            if argv[1:] == ("reload-or-restart", "nebius-vpngw-agent"):
                assert not materialization_path.exists()
            if argv[1:] == ("stop", "frr"):
                frr_active = False
            if argv[1:] == ("is-active", "--quiet", "frr"):
                return CommandResult(0 if frr_active else 3)
            return CommandResult(0)
        if argv[0] in {DataPlaneCommandSet().python, DataPlaneCommandSet().swanctl}:
            return CommandResult(0)
        if argv[0] == DataPlaneCommandSet().vtysh:
            if argv[-1] == "show bgp summary json":
                return CommandResult(
                    0,
                    json.dumps({"ipv4Unicast": {"peers": {peer: {"state": "Active"}}}}),
                )
            if argv[-1] == "show running-config":
                return CommandResult(
                    0,
                    "\n".join(
                        (
                            "route-map ADVERTISE-NONE deny 10",
                            f" neighbor {peer} route-map ADVERTISE-NONE out",
                        )
                    ),
                )
        raise AssertionError(argv)

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        materialization_path=materialization_path,
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(peer,),
        expected_bgp_policy_digest="c" * 64,
        expected_bgp_exports={peer: ("10.96.0.0/13",)},
        runner=runner,
        blocked_preparer=lambda: None,
        passive_materialization_attempts=1,
        bgp_export_attempts=1,
    )

    runtime.enter_passive(
        ControllerAction(
            ActionKind.ENTER_PASSIVE,
            "passive-op",
            "boot-a",
            "node-a",
            "allocation-a",
            "7",
            "a" * 64,
            DigestSet("a" * 64, "b" * 64, "c" * 64),
        )
    )

    assert forwarding == "0"
    assert frr_active
    assert not materialization_path.exists()
    assert runtime.mode() is DataPlaneMode.PASSIVE
    assert (DataPlaneCommandSet().systemctl, "stop", "frr") not in commands


def _repair_action(*, deadline: float, reasons: tuple[str, ...]) -> ControllerAction:
    return ControllerAction(
        kind=ActionKind.REPAIR_LOCAL_DATAPLANE,
        operation_id="boot-a:1:repair-local-dataplane:node-a",
        boot_id="boot-a",
        target_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
        generation_id="a" * 64,
        digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
        repair_deadline_at=deadline,
        repair_reasons=reasons,
    )


def test_local_repair_uses_only_the_budget_before_reserved_fence(tmp_path: Path) -> None:
    calls: list[tuple[tuple[str, ...], float]] = []

    def runner(argv, timeout: float) -> CommandResult:
        calls.append((tuple(argv), timeout))
        return CommandResult(0, "failed" if "show" in argv else "")

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "state.json",
        guard_path=tmp_path / "guard.json",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest=hashlib.sha256(b"{}").hexdigest(),
        runner=runner,
        monotonic_clock=lambda: 10.0,
    )

    runtime.repair_local(_repair_action(deadline=15.0, reasons=("daemon-failed:frr",)))

    assert calls[0][0] == (
        DataPlaneCommandSet().systemctl,
        "show",
        "frr",
        "--property=ActiveState",
        "--value",
    )
    assert calls[1:] == [
        (
            (DataPlaneCommandSet().systemctl, "restart", "frr"),
            4.0,
        )
    ]


def test_xfrm_loss_repairs_the_encrypted_path_before_bgp(tmp_path: Path) -> None:
    calls: list[tuple[str, ...]] = []

    def runner(argv, _timeout: float) -> CommandResult:
        calls.append(tuple(argv))
        return CommandResult(0, "failed" if "show" in argv else "")

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "state.json",
        guard_path=tmp_path / "guard.json",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest=hashlib.sha256(b"{}").hexdigest(),
        runner=runner,
        monotonic_clock=lambda: 10.0,
    )

    with pytest.raises(RuntimeError, match="confirmed component defect"):
        runtime.repair_local(
            _repair_action(deadline=15.0, reasons=("bgp-not-ready", "xfrm-not-ready"))
        )
    assert calls == []


def test_late_successful_local_repair_still_physically_fences(tmp_path: Path) -> None:
    now = [10.0]
    calls: list[tuple[str, ...]] = []

    def runner(argv, _timeout: float) -> CommandResult:
        command = tuple(argv)
        calls.append(command)
        if command[1:] == ("restart", "frr"):
            now[0] = 14.1
        if command[1:] == ("-n", "net.ipv4.ip_forward"):
            return CommandResult(0, "0\n")
        return CommandResult(0, "failed" if "show" in argv else "")

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "state.json",
        guard_path=tmp_path / "guard.json",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest=hashlib.sha256(b"{}").hexdigest(),
        runner=runner,
        monotonic_clock=lambda: now[0],
    )

    runtime.repair_local(_repair_action(deadline=15.0, reasons=("daemon-failed:frr",)))

    assert calls[1:] == [
        (DataPlaneCommandSet().systemctl, "restart", "frr"),
        (DataPlaneCommandSet().sysctl, "-w", "net.ipv4.ip_forward=0"),
        (DataPlaneCommandSet().sysctl, "-n", "net.ipv4.ip_forward"),
    ]
    assert json.loads((tmp_path / "state.json").read_text())["mode"] == "blocked"


def test_expired_local_repair_physically_fences_without_routing_lock(tmp_path: Path) -> None:
    calls: list[tuple[str, ...]] = []

    def runner(argv, _timeout: float) -> CommandResult:
        command = tuple(argv)
        calls.append(command)
        if command[1:] == ("-n", "net.ipv4.ip_forward"):
            return CommandResult(0, "0\n")
        return CommandResult(0, "failed" if "show" in argv else "")

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "state.json",
        guard_path=tmp_path / "guard.json",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest=hashlib.sha256(b"{}").hexdigest(),
        runner=runner,
        routing_lock_path=tmp_path / "never-acquired.lock",
        monotonic_clock=lambda: 14.1,
    )

    runtime.repair_local(_repair_action(deadline=15.0, reasons=("daemon-failed:strongswan",)))

    assert calls == [
        (DataPlaneCommandSet().sysctl, "-w", "net.ipv4.ip_forward=0"),
        (DataPlaneCommandSet().sysctl, "-n", "net.ipv4.ip_forward"),
    ]
    assert not (tmp_path / "never-acquired.lock").exists()
    assert json.loads((tmp_path / "state.json").read_text())["mode"] == "blocked"


@pytest.mark.parametrize("inventory", ["[]", '["edge"]', "missing-key", "{}", '["edge", "edge"]'])
@pytest.mark.parametrize("mode", [DataPlaneMode.ACTIVE, DataPlaneMode.PASSIVE])
def test_daemon_configuration_loss_is_a_local_defect_and_reload_is_bounded(
    tmp_path, inventory, mode
):
    from nebius_vpngw import ipsec_observation

    calls = []

    def runner(argv, timeout):
        calls.append((tuple(argv), timeout))
        if argv[1:3] == ("show", "strongswan") or argv[1:3] == ("show", "frr"):
            return CommandResult(0, "active")
        if tuple(argv) == (*ipsec_observation.command(), "--configuration"):
            return CommandResult(0, configuration_payload(inventory))
        if argv[1:] == ("-n", "net.ipv4.ip_forward"):
            return CommandResult(0, "1" if mode is DataPlaneMode.ACTIVE else "0")
        if argv[1:] == ("--load-all", "--noprompt"):
            return CommandResult(0, "")
        raise AssertionError(argv)

    state = tmp_path / "state.json"
    state.write_text(json.dumps({"schema": "nebius-vpngw/vm-ha-data-plane-v1", "mode": mode.value}))
    (tmp_path / "guard.json").write_text(
        json.dumps({"guard_boot_id": "boot-a", "data_plane_mode": mode.value})
    )
    runtime = SystemDataPlaneRuntime(
        state_path=state,
        guard_path=tmp_path / "guard.json",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest="a" * 64,
        runner=runner,
        monotonic_clock=lambda: 10.0,
        routing_lock_path=tmp_path / "routing.lock",
    )
    runtime.ipsec_reload_preparer = lambda action, deadline: None
    runtime.ipsec_configuration_provider = lambda: ConfigurationInventory(
        frozenset({"edge"}), frozenset({"ike-psk-1"})
    )
    if inventory in {"[]", "missing-key"}:
        observed = runtime.observe()
        assert observed.ipsec_configuration_missing
        assert not observed.service_healthy
        assert not observed.failed_services
    elif inventory not in {'["edge"]'}:
        with pytest.raises(RuntimeError, match="incomplete"):
            runtime.observe()
    calls.clear()
    runtime.repair_local(
        replace(
            _repair_action(deadline=15.0, reasons=("daemon-configuration-missing:strongswan",)),
            repair_mode=mode,
        )
    )
    effects = [argv for argv, _ in calls if "--load-all" in argv or "restart" in argv]
    assert effects == (
        [(DataPlaneCommandSet().swanctl, "--load-all", "--noprompt")]
        if inventory in {"[]", "missing-key"}
        else []
    )
    assert all(0 < timeout <= 5 for _, timeout in calls)
    assert all(timeout <= 4 for argv, timeout in calls if "--load-all" in argv)


@pytest.mark.parametrize("reason", ["pending", "changed-policy", "passive", "writer"])
def test_missing_configuration_repair_cannot_bypass_policy_or_writer(tmp_path, reason):
    import fcntl

    calls = []

    def command(argv, timeout):
        calls.append(tuple(argv))
        if argv[1:] == ("-n", "net.ipv4.ip_forward"):
            return CommandResult(0, "0" if reason == "passive" else "1")
        return CommandResult(0, "active")

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "state.json",
        guard_path=tmp_path / "guard.json",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest="a" * 64,
        runner=command,
        monotonic_clock=lambda: 10.0,
        routing_lock_path=tmp_path / "routing.lock",
    )
    runtime.state_path.write_text(
        '{"schema":"nebius-vpngw/vm-ha-data-plane-v1","mode":"'
        + ("passive" if reason == "passive" else "active")
        + '"}'
    )

    proofs = []

    def policy():
        proofs.append(reason)
        if reason == "changed-policy":
            raise RuntimeError("current policy unavailable")
        return None

    runtime.ipsec_configuration_provider = policy
    with runtime.routing_lock_path.open("w") as lock:
        if reason == "writer":
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        runtime.repair_local(
            _repair_action(deadline=15.0, reasons=("daemon-configuration-missing:strongswan",))
        )
    assert not any("--load-all" in call or "restart" in call for call in calls)
    assert proofs == ([reason] if reason in {"pending", "changed-policy"} else [])


class FakeCredentialBundle:
    def __init__(self) -> None:
        self.checks = 0

    def revalidate(self) -> None:
        self.checks += 1


@pytest.mark.parametrize(
    "case", ["success", "old-guard", "forwarding", "policy", "writer", "load-failed", "expired"]
)
def test_passive_reload_preserves_fence_and_consumed_attempt(tmp_path, case):
    from nebius_vpngw import ipsec_observation

    calls = []

    def runner(argv, timeout):
        calls.append(tuple(argv))
        if argv[1:] == ("-n", "net.ipv4.ip_forward"):
            return CommandResult(0, "1" if case == "forwarding" else "0")
        if tuple(argv) == (*ipsec_observation.command(), "--configuration"):
            return CommandResult(0, ConfigurationInventory().json())
        if "--load-all" in argv:
            return CommandResult(1 if case == "load-failed" else 0, "")
        return CommandResult(0, "active")

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "state.json",
        guard_path=tmp_path / "guard.json",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest="a" * 64,
        runner=runner,
        monotonic_clock=lambda: 20 if case == "expired" else 10,
        routing_lock_path=tmp_path / "routing.lock",
    )
    runtime.state_path.write_text(
        '{"schema":"nebius-vpngw/vm-ha-data-plane-v1","mode":"passive","boot_id":"boot-a"}'
    )
    runtime.guard_path.write_text(
        json.dumps(
            {
                "guard_boot_id": "old" if case == "old-guard" else "boot-a",
                "data_plane_mode": "passive",
            }
        )
    )
    runtime.ipsec_reload_preparer = lambda action, deadline: None
    runtime.ipsec_configuration_provider = lambda: (
        None
        if case == "policy"
        else ConfigurationInventory(frozenset({"warm"}), frozenset({"ike-psk-1"}))
    )
    state_before, guard_before = runtime.state_path.read_bytes(), runtime.guard_path.read_bytes()
    with runtime.routing_lock_path.open("w") as lock:
        if case == "writer":
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        runtime.repair_local(
            replace(
                _repair_action(deadline=15, reasons=("daemon-configuration-missing:strongswan",)),
                repair_mode=DataPlaneMode.PASSIVE,
            )
        )
    assert [call for call in calls if "--load-all" in call] == (
        [(DataPlaneCommandSet().swanctl, "--load-all", "--noprompt")]
        if case in {"success", "load-failed"}
        else []
    )
    assert not any("restart" in call or "-w" in call for call in calls)
    assert runtime.state_path.read_bytes() == state_before
    assert runtime.guard_path.read_bytes() == guard_before


def _fake_credential_bundle(_binding: VMHARuntimeBinding, _node: object) -> FakeCredentialBundle:
    return FakeCredentialBundle()


def _private_file(path: Path, value: str = "fixture") -> str:
    path.write_text(value, encoding="utf-8")
    path.chmod(0o600)
    return str(path)


@pytest.mark.parametrize("drift", [None, "owner", "revision", "unknown", "passive"])
@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_component_effect_requires_fresh_exact_cloud_owner(tmp_path, drift):
    from tests.unit.test_vm_ha_controller import _owned_cloud

    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        mtls_snapshot_provider=_fake_mtls_snapshot,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    cloud = replace(
        _owned_cloud(),
        allocation_id=ports.binding.shared_allocation_id,
        observed_owner_node_id=ports.local.node_id,
        former_owner_node_id=ports.peer.node_id,
        ownership_epoch="7",
    )
    if drift == "owner":
        cloud = replace(cloud, observed_owner_node_id=ports.peer.node_id)
    elif drift == "revision":
        cloud = replace(cloud, ownership_epoch="8")
    elif drift == "unknown":
        cloud = replace(cloud, authoritative=False)
    ports.peer_runtime.clock = lambda: 10
    reads, effects = [], []
    ports.cloud.observe = lambda: reads.append(True) or cloud
    ports.data_plane.current = DataPlaneMode.PASSIVE if drift == "passive" else DataPlaneMode.ACTIVE
    ports.data_plane.repair_local = effects.append
    action = replace(
        _repair_action(deadline=15, reasons=("daemon-configuration-missing:strongswan",)),
        target_node_id=ports.local.node_id,
        digests=DigestSet(
            ports.binding.configuration_digest,
            ports.binding.static_routes_digest,
            ports.binding.bgp_policy_digest,
        ),
    )
    try:
        if drift:
            with pytest.raises(RuntimeError, match="ownership changed"):
                ports.handlers()[action.kind](action)
        else:
            ports.handlers()[action.kind](action)
        assert reads == [True]
        assert effects == ([action] if drift is None else [])
    finally:
        ports.close()


@pytest.mark.parametrize(
    "drift",
    [None, "owner", "revision", "attachment", "unknown", "active", "stale-peer", "unhealthy-peer"],
)
@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_passive_component_effect_rechecks_owner_and_peer(tmp_path, drift):
    from tests.unit.test_standby_configuration_recovery import standby_snapshot

    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        mtls_snapshot_provider=_fake_mtls_snapshot,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    snapshot = standby_snapshot()
    cloud = replace(
        snapshot.cloud,
        allocation_id=ports.binding.shared_allocation_id,
        observed_owner_node_id=ports.peer.node_id,
        former_owner_node_id=ports.peer.node_id,
        ownership_epoch="7",
    )
    peer = replace(
        snapshot.peer_heartbeat,
        node_id=ports.peer.node_id,
        observed_owner_id=ports.peer.node_id,
    )
    if drift == "owner":
        cloud = replace(cloud, observed_owner_node_id=ports.local.node_id)
    elif drift == "revision":
        cloud = replace(cloud, ownership_epoch="8")
    elif drift == "attachment":
        cloud = replace(cloud, candidate_attachment_absent=False)
    elif drift == "unknown":
        cloud = replace(cloud, authoritative=False)
    elif drift == "stale-peer":
        peer = replace(peer, authority_valid_until=99)
    elif drift == "unhealthy-peer":
        peer = replace(peer, service_healthy=False)
    calls, effects = [], []
    ports.cloud.observe = lambda: calls.append("cloud") or cloud
    ports.peer_runtime.observe = lambda: calls.append("peer") or (peer, 99)
    ports.peer_runtime.clock = lambda: 100
    ports.data_plane.current = DataPlaneMode.ACTIVE if drift == "active" else DataPlaneMode.PASSIVE
    ports.data_plane.repair_local = effects.append
    action = replace(
        _repair_action(deadline=105, reasons=("daemon-configuration-missing:strongswan",)),
        target_node_id=ports.local.node_id,
        repair_mode=DataPlaneMode.PASSIVE,
        digests=DigestSet(
            ports.binding.configuration_digest,
            ports.binding.static_routes_digest,
            ports.binding.bgp_policy_digest,
        ),
    )
    try:
        if drift:
            with pytest.raises(RuntimeError, match="ownership changed"):
                ports.handlers()[action.kind](action)
        else:
            ports.handlers()[action.kind](action)
        assert calls == ["cloud", "peer"]
        assert effects == ([action] if drift is None else [])
    finally:
        ports.close()


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_readiness_fails_closed_while_passive_services_are_not_materialized(
    tmp_path: Path,
) -> None:
    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        mtls_snapshot_provider=_fake_mtls_snapshot,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=UnavailableDataPlane,
    )

    assert ports.routes.readiness() == LocalReadiness(
        False, False, False, False, sample_complete=False, protection_ready=False
    )
    ports.close()


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_passive_readiness_fails_closed_on_routing_hygiene_drift(
    tmp_path: Path,
) -> None:
    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    ports.data_plane.current = DataPlaneMode.PASSIVE  # type: ignore[attr-defined]
    clean = ports.data_plane.observe()
    ports.data_plane.observe = lambda: replace(  # type: ignore[method-assign]
        clean, routing_hygiene_ready=False
    )

    passive = ports.routes.readiness()
    assert passive.routing_hygiene_ready is False
    assert passive.transfer_ready is False
    assert passive.path_degraded is True
    assert "routing-hygiene-not-ready" in passive.blocked_reasons
    assert "routing-hygiene-not-ready" in passive.degraded_reasons

    ports.data_plane.current = DataPlaneMode.ACTIVE  # type: ignore[attr-defined]
    active = ports.routes.readiness()
    assert active.routing_hygiene_ready is False
    assert active.promotion_ready is False
    ports.close()


def test_cold_standby_cannot_bypass_routing_hygiene() -> None:
    readiness = LocalReadiness(
        True,
        False,
        True,
        False,
        candidate_preparation_required=True,
        cold_standby_ready=True,
        routing_hygiene_ready=False,
        protection_ready=True,
    )

    assert readiness.transfer_ready is False
    assert readiness.transfer_blocked_reasons == (
        "static-routes-not-ready",
        "xfrm-not-ready",
        "routing-hygiene-not-ready",
    )


@pytest.mark.parametrize(
    ("route_allocation_id", "exact_route", "route_present"),
    [
        ("primary-allocation", True, True),
        ("allocation-a", True, True),
        ("allocation-a", False, True),
        ("allocation-a", False, False),
    ],
)
@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_route_plan_adopts_only_an_exact_approval_bound_route(
    tmp_path: Path,
    route_allocation_id: str,
    exact_route: bool,
    route_present: bool,
) -> None:
    config = _runtime_config(tmp_path)
    static_json = json.dumps(
        [{"connection": "site-a", "remote_prefixes": ["10.20.0.0/16"]}],
        sort_keys=True,
        separators=(",", ":"),
    )
    generation = config["generation"]
    readiness = config["readiness"]
    runtime_binding = config["runtime_binding"]
    assert isinstance(generation, dict)
    assert isinstance(readiness, dict)
    assert isinstance(runtime_binding, dict)
    manifests = generation["logical_manifests"]
    digests = generation["digests"]
    assert isinstance(manifests, dict)
    assert isinstance(digests, dict)
    static_digest = hashlib.sha256(static_json.encode()).hexdigest()
    manifests["static_routes_json"] = static_json
    digests["static_routes"] = static_digest
    readiness_digests = readiness["digests"]
    assert isinstance(readiness_digests, dict)
    readiness_digests["static_routes"] = static_digest
    runtime_binding["static_routes_digest"] = static_digest
    target = VMHARouteTarget.model_validate(runtime_binding["route_targets"][0])
    runtime_binding["migration_routes"] = [
        {
            "allocation_id": route_allocation_id,
            "name": "vpngw-10.20.0.0-16",
            "prefix": "10.20.0.0/16",
            "resource_revision": "7",
            "route_id": "route-old",
            "route_target": target.model_dump(mode="json"),
        }
    ]

    class MigrationRouteBackend(FakeRouteBackend):
        def verify_migration_route(self, _binding: object) -> bool:
            return exact_route

        def list_routes(self, target, ownership):
            if not route_present:
                return ()
            owner = ownership.get("route-old")
            if owner is None:
                return (
                    RouteOccupancySnapshot(
                        "route-old", "10.20.0.0/16", route_allocation_id, target
                    ),
                )
            return (
                ManagedRouteSnapshot(
                    route_id="route-old",
                    prefix="10.20.0.0/16",
                    allocation_id=route_allocation_id,
                    ownership=owner,
                ),
            )

    backend = MigrationRouteBackend()
    ports = build_runtime_ports(
        config,
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: backend,
        data_plane_factory=FakeDataPlane,
    )
    ownership = VerifiedAllocationOwnership(
        cluster_id="cluster-a",
        candidate_node_id="node-a",
        observed_owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
    )

    if not route_present:
        # The approved route is gone (for example the owner deleted it after a
        # stable BGP withdrawal): nothing is adopted and a fresh route is planned.
        plan = ports.routes._plan(
            ownership,
            RouteTransitionState(0.0),
            prepare_authority=True,
        )
        assert ports.routes.store.load_ledger() == {}
        assert [(m.kind, m.prefix, m.route_id) for m in plan.mutations] == [
            (RouteMutationKind.CREATE, "10.20.0.0/16", None)
        ]
    elif not exact_route:
        with pytest.raises(RuntimeError, match="changed before adoption"):
            ports.routes._plan(
                ownership,
                RouteTransitionState(0.0),
                prepare_authority=True,
            )
        assert ports.routes.store.load_ledger() == {}
    else:
        plan = ports.routes._plan(
            ownership,
            RouteTransitionState(0.0),
            prepare_authority=True,
        )
        if route_allocation_id == "primary-allocation":
            assert len(plan.mutations) == 1
            assert plan.mutations[0].kind is RouteMutationKind.REPLACE
            assert plan.mutations[0].route_id == "route-old"
            assert plan.mutations[0].allocation_id == "allocation-a"
        else:
            assert plan.mutations == ()
            assert plan.blocked_reasons == ()
        assert ports.routes.store.load_ledger()["route-old"] == ManagedRouteOwnership(
            "cluster-a",
            ManagedRouteKind.STATIC,
            target,
        )
    ports.close()


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_route_plan_adopts_peer_authored_cloud_authority_route(tmp_path: Path) -> None:
    # A member re-promoted after a peer failover never recorded the peer-authored
    # successor route in its own durable ledger. list_routes surfaces it as owned
    # via the published cloud authority labels; promotion must persist that locally
    # so _apply_mutation can reconcile it instead of raising the authority guard.
    config = _runtime_config(tmp_path)
    runtime_binding = config["runtime_binding"]
    assert isinstance(runtime_binding, dict)
    runtime_binding["migration_routes"] = []
    target = VMHARouteTarget.model_validate(runtime_binding["route_targets"][0])
    owned = ManagedRouteOwnership("cluster-a", ManagedRouteKind.BGP, target)

    class CloudAuthorityBackend(FakeRouteBackend):
        def list_routes(self, _target, _ownership):
            return (
                ManagedRouteSnapshot(
                    route_id="route-peer",
                    prefix="10.30.0.0/16",
                    allocation_id="allocation-a",
                    ownership=owned,
                ),
            )

    backend = CloudAuthorityBackend()
    ports = build_runtime_ports(
        config,
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: backend,
        data_plane_factory=FakeDataPlane,
    )
    try:
        assert ports.routes.store.load_ledger() == {}
        ports.routes._plan(
            VerifiedAllocationOwnership(
                cluster_id="cluster-a",
                candidate_node_id="node-a",
                observed_owner_node_id="node-a",
                allocation_id="allocation-a",
                ownership_epoch="7",
            ),
            RouteTransitionState(0.0),
            prepare_authority=True,
        )
        assert ports.routes.store.load_ledger() == {"route-peer": owned}
    finally:
        ports.close()


@pytest.mark.parametrize("omit_adoption", [False, True])
@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_two_real_route_runtimes_reconcile_peer_successors_on_reverse_takeover(
    tmp_path, monkeypatch, omit_adoption
):
    """Independent durable ledgers, real planning/effects/receipts, one cloud view."""
    from nebius_vpngw.agent.vm_ha.runtime import BoundRouteRuntime

    cloud = SimpleNamespace(owner="node-a", epoch="1", routes={}, mutations=[], serial=0)
    now = [0.0]

    class SharedBackend(FakeRouteBackend):
        def list_routes(self, _target, _ledger):
            return tuple(cloud.routes.values())

        def stably_absent_ledger_route_ids(self, ledger):
            return frozenset(set(ledger) - set(cloud.routes))

        def synchronize_authority_labels(self, ledger):
            for route_id, route in cloud.routes.items():
                if route_id in ledger:
                    assert ledger[route_id] == route.ownership

        def apply_mutation(self, mutation):
            cloud.mutations.append((cloud.owner, mutation))
            if mutation.kind is RouteMutationKind.DELETE:
                assert cloud.routes[mutation.route_id].ownership == ManagedRouteOwnership(
                    mutation.cluster_id, mutation.route_kind, mutation.route_target
                )
                del cloud.routes[mutation.route_id]
                return None
            assert mutation.kind is RouteMutationKind.CREATE
            cloud.serial += 1
            route_id = f"{cloud.owner}-route-{cloud.serial}"
            cloud.routes[route_id] = ManagedRouteSnapshot(
                route_id,
                mutation.prefix,
                mutation.allocation_id,
                ManagedRouteOwnership(
                    mutation.cluster_id, mutation.route_kind, mutation.route_target
                ),
            )
            return route_id

    ports = {}
    try:
        for node in ("node-a", "node-b"):
            root = tmp_path / node
            root.mkdir()
            config = _runtime_config(root)
            config["node"] = {"node_id": node, "role": "active" if node == "node-a" else "passive"}
            policy = json.dumps([{"connection": "site", "remote_prefixes": []}])
            policy_digest = hashlib.sha256(policy.encode()).hexdigest()
            config["generation"]["logical_manifests"]["bgp_policy_json"] = policy
            config["generation"]["digests"]["bgp_policy"] = policy_digest
            config["readiness"]["digests"]["bgp_policy"] = policy_digest
            config["runtime_binding"]["bgp_policy_digest"] = policy_digest
            config["gateway"] = {"local_prefixes": ["10.96.0.0/13"]}
            config["connections"] = [
                {
                    "name": "site",
                    "routing_mode": "bgp",
                    "tunnels": [
                        {"name": "site-a", "inner_remote_ip": "169.254.10.2", "ha_role": "active"}
                    ],
                }
            ]
            runtime = build_runtime_ports(
                config,
                state_dir=root / "state",
                replay_store=MemoryReplayStore(),
                credential_bundle_factory=_fake_credential_bundle,
                route_backend_factory=lambda _services: SharedBackend(),
                data_plane_factory=FakeDataPlane,
            )
            ports[node] = runtime
            runtime.routes.clock = lambda: now[0]
            runtime.cloud.observe = lambda: CloudObservation(
                authoritative=True,
                allocation_id="allocation-a",
                observed_owner_node_id=cloud.owner,
                former_owner_node_id="node-b" if cloud.owner == "node-a" else "node-a",
                former_owner_compute_state=ComputeState.STOPPED,
                former_attachment_absent=True,
                candidate_attachment_exact=True,
                ownership_re_read_exact=True,
                ownership_epoch=cloud.epoch,
            )
            observed = replace(
                runtime.data_plane.observe(),
                configured_bgp_sessions=frozenset({"peer"}),
                established_bgp_sessions=frozenset({"peer"}),
                learned_bgp_prefixes=frozenset(
                    {"10.30.0.0/16" if node == "node-a" else "10.40.0.0/16"}
                ),
                usable_xfrm_prefixes=frozenset({"10.30.0.0/16", "10.40.0.0/16"}),
                observed_bgp_policy_digest=runtime.routes.expected_import_policy_digest,
            )
            runtime.data_plane.observe = lambda observed=observed: observed
            assert runtime.routes.store.load_ledger() == {}
        if omit_adoption:
            monkeypatch.setattr(BoundRouteRuntime, "_adopt_cloud_authority_routes", lambda *_: None)

        def reconcile_owner(node, epoch):
            cloud.owner, cloud.epoch = node, str(epoch)
            runtime = ports[node]
            # Preserve the actual hold-down and three-observation withdrawal rule.
            for tick in range(5):
                now[0] += 31
                action = ControllerAction(
                    ActionKind.RECONCILE_ROUTES,
                    f"{node}:{epoch}:{tick}",
                    f"boot-{node}",
                    node,
                    "allocation-a",
                    cloud.epoch,
                    "a" * 64,
                    DigestSet(
                        "a" * 64,
                        runtime.binding.static_routes_digest,
                        runtime.binding.bgp_policy_digest,
                    ),
                    ownership_incarnation=epoch,
                    takeover_fence_required=True,
                )
                runtime.routes.reconcile(action)
                receipt = runtime.routes.store.load_route_reconciliation_receipt()
                assert receipt["context"] == runtime.routes._context(action, "cluster-a").to_dict()
                assert runtime.routes.store.load_pending_mutation() is None

        reconcile_owner("node-a", 1)
        original = next(iter(cloud.routes))
        assert original.startswith("node-a-")
        assert ports["node-b"].routes.store.load_ledger() == {}
        if omit_adoption:
            with pytest.raises(RuntimeError, match="exact durable receipt"):
                reconcile_owner("node-b", 2)
            assert original in cloud.routes
            pending = ports["node-b"].routes.store.load_pending_mutation()
            assert pending.mutation.route_id == original
            assert pending.mutation.kind is RouteMutationKind.DELETE
            assert original not in ports["node-b"].routes.store.load_ledger()
            assert not any(m.kind is RouteMutationKind.DELETE for _, m in cloud.mutations)
            return
        reconcile_owner("node-b", 2)
        assert len(cloud.routes) == 1
        successor = next(iter(cloud.routes))
        assert successor.startswith("node-b-") and original not in cloud.routes
        assert successor not in ports["node-a"].routes.store.load_ledger()
        reconcile_owner("node-a", 3)
        assert len(cloud.routes) == 1 and successor not in cloud.routes
        assert next(iter(cloud.routes)).startswith("node-a-")
        assert [
            (node, mutation.route_id)
            for node, mutation in cloud.mutations
            if mutation.kind is RouteMutationKind.DELETE
        ] == [
            ("node-b", original),
            ("node-a", successor),
        ]
    finally:
        for runtime in ports.values():
            runtime.close()


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_cloud_authority_adoption_ignores_foreign_cluster_routes(tmp_path: Path) -> None:
    # Only routes whose cloud labels prove *this* cluster's authority are adopted;
    # a foreign-cluster route is never pulled into the local ledger.
    config = _runtime_config(tmp_path)
    runtime_binding = config["runtime_binding"]
    assert isinstance(runtime_binding, dict)
    runtime_binding["migration_routes"] = []
    target = VMHARouteTarget.model_validate(runtime_binding["route_targets"][0])
    foreign = ManagedRouteOwnership("other-cluster", ManagedRouteKind.BGP, target)

    class ForeignAuthorityBackend(FakeRouteBackend):
        def list_routes(self, _target, _ownership):
            return (
                ManagedRouteSnapshot(
                    route_id="route-foreign",
                    prefix="10.40.0.0/16",
                    allocation_id="allocation-z",
                    ownership=foreign,
                ),
            )

    backend = ForeignAuthorityBackend()
    ports = build_runtime_ports(
        config,
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: backend,
        data_plane_factory=FakeDataPlane,
    )
    try:
        ledger: dict[str, ManagedRouteOwnership] = {}
        ports.routes._adopt_cloud_authority_routes(ledger)
        assert ledger == {}
        assert ports.routes.store.load_ledger() == {}
    finally:
        ports.close()


@pytest.mark.parametrize(
    ("routing_mode", "progress_at"),
    [("static", None), ("bgp", None), ("bgp", 2), ("bgp", 3)],
)
@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_route_reconcile_uses_same_cycle_adopted_migration_ledger(
    tmp_path: Path,
    routing_mode: str,
    progress_at: int | None,
) -> None:
    config = _runtime_config(tmp_path)
    static_json = json.dumps(
        [{"connection": "site-a", "remote_prefixes": ["10.20.0.0/16"]}],
        sort_keys=True,
        separators=(",", ":"),
    )
    generation = config["generation"]
    readiness = config["readiness"]
    runtime_binding = config["runtime_binding"]
    assert isinstance(generation, dict)
    assert isinstance(readiness, dict)
    assert isinstance(runtime_binding, dict)
    manifests = generation["logical_manifests"]
    generation_digests = generation["digests"]
    readiness_digests = readiness["digests"]
    assert isinstance(manifests, dict)
    assert isinstance(generation_digests, dict)
    assert isinstance(readiness_digests, dict)
    static_digest = hashlib.sha256(static_json.encode()).hexdigest()
    manifest_kind = "static_routes" if routing_mode == "static" else "bgp_policy"
    manifests[manifest_kind + "_json"] = static_json
    generation_digests[manifest_kind] = static_digest
    readiness_digests[manifest_kind] = static_digest
    runtime_binding[manifest_kind + "_digest"] = static_digest
    if routing_mode == "bgp":
        config["gateway"] = {"local_prefixes": ["10.96.0.0/13"]}
        config["connections"] = [
            {
                "name": "site-a",
                "routing_mode": "bgp",
                "tunnels": [
                    {"name": "peer", "inner_remote_ip": "169.254.10.2", "ha_role": "active"}
                ],
            }
        ]
    target = VMHARouteTarget.model_validate(runtime_binding["route_targets"][0])
    runtime_binding["migration_routes"] = [
        {
            "allocation_id": "ordinary-allocation",
            "name": "vpngw-10.20.0.0-16",
            "prefix": "10.20.0.0/16",
            "resource_revision": "7",
            "route_id": "route-old",
            "route_target": target.model_dump(mode="json"),
        }
    ]

    class MigrationRouteBackend(FakeRouteBackend):
        def __init__(self) -> None:
            super().__init__()
            self.successor = False
            self.effects = []
            self.adoptions = 0

        def verify_migration_route(self, _binding: object) -> bool:
            self.adoptions += 1
            return not self.successor

        def list_routes(self, _target, ownership):
            route_id = "route-new" if self.successor else "route-old"
            owner = ownership.get(route_id)
            if owner is None:
                return (
                    RouteOccupancySnapshot(route_id, "10.20.0.0/16", "ordinary-allocation", target),
                )
            return (
                ManagedRouteSnapshot(
                    route_id=route_id,
                    prefix="10.20.0.0/16",
                    allocation_id=("allocation-a" if self.successor else "ordinary-allocation"),
                    ownership=owner,
                    rollback=(
                        None
                        if self.successor
                        else RouteRollbackSnapshot(
                            route_id="route-old",
                            resource_version="7",
                            name="vpngw-10.20.0.0-16",
                            labels=(),
                            description="",
                            prefix="10.20.0.0/16",
                            allocation_id="ordinary-allocation",
                            route_target=target,
                        )
                    ),
                ),
            )

        def apply_mutation(self, mutation: RouteMutation) -> str | None:
            assert mutation.kind is RouteMutationKind.REPLACE
            assert mutation.route_id == "route-old"
            self.effects.append(mutation)
            self.successor = True
            return "route-new"

    backend = MigrationRouteBackend()
    ports = build_runtime_ports(
        config,
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: backend,
        data_plane_factory=FakeDataPlane,
    )
    ports.cloud.observe = lambda: CloudObservation(
        authoritative=True,
        allocation_id="allocation-a",
        observed_owner_node_id="node-a",
        former_owner_node_id="node-b",
        former_owner_compute_state=ComputeState.RUNNING,
        former_attachment_absent=True,
        candidate_attachment_exact=True,
        ownership_re_read_exact=True,
        ownership_epoch="7",
    )
    action = ControllerAction(
        ActionKind.RECONCILE_ROUTES,
        "boot-a:9:reconcile-routes:node-a",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet(
            "a" * 64,
            ports.binding.static_routes_digest,
            ports.binding.bgp_policy_digest,
        ),
        takeover_fence_required=False,
    )

    if routing_mode == "bgp":
        baseline = ports.data_plane.observe()
        samples = 0

        def observe():
            nonlocal samples
            samples += 1
            ready = progress_at is None or samples >= progress_at
            prefixes = frozenset({"10.20.0.0/16"}) if ready else frozenset()
            return replace(
                baseline,
                configured_bgp_sessions=frozenset({"peer"}),
                established_bgp_sessions=frozenset({"peer"}),
                learned_bgp_prefixes=prefixes,
                usable_xfrm_prefixes=prefixes,
                observed_bgp_policy_digest=ports.routes.expected_import_policy_digest,
            )

        ports.data_plane.observe = observe
    if progress_at is not None:
        assert ports.routes.reconcile(action) is RepairDisposition.DEFERRED
        assert backend.effects == [] and backend.adoptions == 0
        assert ports.routes.store.load_ledger() == {}
        assert ports.routes.store.load_pending_mutation() is None
        assert ports.routes.store.load_route_reconciliation_receipt() is None
    assert ports.routes.reconcile(action) is None

    assert backend.successor is True
    assert len(backend.effects) == 1 and backend.adoptions > 0
    assert ports.routes.store.load_ledger() == {
        "route-new": ManagedRouteOwnership(
            "cluster-a",
            ManagedRouteKind.STATIC if routing_mode == "static" else ManagedRouteKind.BGP,
            target,
        )
    }
    assert ports.routes.receipt_context() is not None
    ports.close()


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_non_owner_observes_no_stale_route_receipt_without_blocking_snapshot(
    tmp_path: Path,
) -> None:
    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    context = RouteReconciliationContext(
        operation_id="route-op",
        cluster_id="cluster-a",
        owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
        generation_id="a" * 64,
        configuration_digest="a" * 64,
        static_routes_digest=ports.binding.static_routes_digest,
        bgp_policy_digest=ports.binding.bgp_policy_digest,
        ownership_incarnation=0,
    )
    ports.routes.store.save_route_reconciliation_receipt(
        RouteReconciliationReceipt(context=context, plan_digest="d" * 64).to_dict()
    )
    ports.cloud.observe = lambda: CloudObservation(
        authoritative=True,
        allocation_id="allocation-a",
        observed_owner_node_id="node-b",
        former_owner_node_id="node-a",
        former_owner_compute_state=ComputeState.RUNNING,
        former_attachment_absent=False,
        candidate_attachment_exact=False,
        ownership_re_read_exact=False,
        ownership_epoch="8",
    )

    assert ports.routes.receipt_context() is None
    ports.close()


@pytest.mark.parametrize(
    ("blockers", "mutations", "current"),
    [
        ((), (), True),
        (("required-bgp-prefixes-lack-usable-xfrm-next-hop",), (), True),
        (("required-bgp-prefixes-not-learned",), (), True),
        (("configured-bgp-sessions-not-established",), (), True),
        (("bgp-import-policy-mismatch",), (), False),
        (("no-configured-bgp-sessions",), (), False),
        (("foreign-route-conflict:table:10.0.0.0/24",), (), False),
        (("unknown-evidence",), (), False),
        ((), ("required-mutation",), False),
    ],
)
@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_rejoined_guarded_former_does_not_invalidate_durable_route_receipt(
    tmp_path: Path,
    blockers,
    mutations,
    current,
) -> None:
    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    context = RouteReconciliationContext(
        operation_id="route-op",
        cluster_id="cluster-a",
        owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
        generation_id="a" * 64,
        configuration_digest="a" * 64,
        static_routes_digest=ports.binding.static_routes_digest,
        bgp_policy_digest=ports.binding.bgp_policy_digest,
        ownership_incarnation=1,
    )
    ports.routes.store.save_route_reconciliation_receipt(
        RouteReconciliationReceipt(context=context, plan_digest="d" * 64).to_dict()
    )
    ports.cloud.observe = lambda: CloudObservation(
        authoritative=True,
        allocation_id="allocation-a",
        observed_owner_node_id="node-a",
        former_owner_node_id="node-b",
        former_owner_compute_state=ComputeState.RUNNING,
        former_attachment_absent=True,
        candidate_attachment_exact=True,
        ownership_re_read_exact=True,
        ownership_epoch="7",
    )
    plan = SimpleNamespace(blocked_reasons=blockers, mutations=mutations)
    ports.routes._plan = (  # type: ignore[method-assign]
        lambda _ownership, _state, **_kwargs: plan
    )
    ports.routes._plan_digest = lambda _plan: "d" * 64  # type: ignore[method-assign]

    observed = ports.routes.receipt_context()

    assert (observed is not None) is current
    if observed is not None:
        assert observed.owner_node_id == "node-a"
        assert observed.ownership_incarnation == 1
    ports.close()


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_owner_route_receipt_is_unproven_until_local_data_plane_materializes(
    tmp_path: Path,
) -> None:
    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=UnavailableDataPlane,
    )
    context = RouteReconciliationContext(
        operation_id="route-op",
        cluster_id="cluster-a",
        owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
        generation_id="a" * 64,
        configuration_digest="a" * 64,
        static_routes_digest=ports.binding.static_routes_digest,
        bgp_policy_digest=ports.binding.bgp_policy_digest,
        ownership_incarnation=1,
    )
    ports.routes.store.save_route_reconciliation_receipt(
        RouteReconciliationReceipt(context=context, plan_digest="d" * 64).to_dict()
    )
    ports.cloud.observe = lambda: CloudObservation(
        authoritative=True,
        allocation_id="allocation-a",
        observed_owner_node_id="node-a",
        former_owner_node_id="node-b",
        former_owner_compute_state=ComputeState.RUNNING,
        former_attachment_absent=True,
        candidate_attachment_exact=True,
        ownership_re_read_exact=True,
        ownership_epoch="7",
    )

    assert ports.routes.receipt_context() is None
    ports.close()


def test_bound_cloud_transfer_uses_one_candidate_revision_boundary(tmp_path: Path) -> None:
    config = _runtime_config(tmp_path)
    binding = VMHARuntimeBinding.model_validate(config["runtime_binding"])
    local = next(node for node in binding.nodes if node.role.value == "passive")
    peer = next(node for node in binding.nodes if node.node_id != local.node_id)
    state = {
        "owner": AllocationOwner(peer.compute_id, peer.network_interface_name),
        "former_state": InstanceCloudState.RUNNING,
        "candidate_revision": "3",
    }

    class Adapter:
        def observe_cluster(self, **_kwargs: object) -> ClusterCloudObservation:
            owner = state["owner"]
            candidate_allocation = (
                binding.shared_allocation_id
                if owner == AllocationOwner(local.compute_id, local.network_interface_name)
                else ""
            )
            former_allocation = (
                binding.shared_allocation_id
                if owner == AllocationOwner(peer.compute_id, peer.network_interface_name)
                else ""
            )
            return ClusterCloudObservation(
                allocation=AllocationObservation(binding.shared_allocation_id, owner),
                former=ComputeObservation(
                    peer.compute_id,
                    state["former_state"],
                    "9",
                    ((peer.network_interface_name, "former-primary"),),
                    (
                        (
                            peer.network_interface_name,
                            (former_allocation,) if former_allocation else (),
                        ),
                    ),
                ),
                candidate=ComputeObservation(
                    local.compute_id,
                    InstanceCloudState.RUNNING,
                    state["candidate_revision"],
                    ((local.network_interface_name, "candidate-primary"),),
                    (
                        (
                            local.network_interface_name,
                            (candidate_allocation,) if candidate_allocation else (),
                        ),
                    ),
                ),
                former_owner=AllocationOwner(peer.compute_id, peer.network_interface_name),
                candidate_owner=AllocationOwner(local.compute_id, local.network_interface_name),
            )

        def request_stop(self, _compute_id: str, _operation_id: str) -> bool:
            state["former_state"] = InstanceCloudState.STOPPED
            return True

        def require_former_attachment_absent(self, *_args: object) -> None:
            state["owner"] = None

        def require_candidate_attachment(self, *_args: object) -> None:
            state["owner"] = AllocationOwner(local.compute_id, local.network_interface_name)
            state["candidate_revision"] = "4"

        def require_compute_attachment(self, *_args: object, **_kwargs: object) -> None:
            return None

    targets = []
    runtime = BoundCloudRuntime(
        binding,
        local,
        peer,
        Adapter(),  # type: ignore[arg-type]
        settle_cloud_operation=lambda _id, _kind, target: targets.append(target),
    )
    action = lambda kind: ControllerAction(  # noqa: E731
        kind,
        f"op-{kind.value}",
        "boot-a",
        peer.node_id
        if kind in {ActionKind.STOP_FORMER_OWNER, ActionKind.DETACH_FORMER_ATTACHMENT}
        else local.node_id,
        binding.shared_allocation_id,
        "3",
        binding.generation_id,
        DigestSet(
            binding.configuration_digest,
            binding.static_routes_digest,
            binding.bgp_policy_digest,
        ),
    )

    assert runtime.observe().ownership_epoch == "3"
    runtime.stop_former(action(ActionKind.STOP_FORMER_OWNER))
    runtime.detach_former(action(ActionKind.DETACH_FORMER_ATTACHMENT))
    assert runtime.observe().ownership_epoch == "3"
    runtime.attach_candidate(action(ActionKind.ATTACH_CANDIDATE))
    assert targets == [peer.compute_id, peer.compute_id, local.compute_id]
    runtime.settle_pending_action(action(ActionKind.DETACH_CANDIDATE_FOR_REPROOF))
    assert targets[-1] == local.compute_id
    attached = runtime.observe()
    assert attached.ownership_epoch == "4"
    assert attached.ownership_re_read_exact is True
    runtime.confirm_candidate(
        replace(
            action(ActionKind.CONFIRM_CANDIDATE_OWNERSHIP),
            ownership_epoch="4",
        )
    )
    assert runtime.observe().ownership_re_read_exact is True


@pytest.mark.parametrize("role", ["active", "passive"])
def test_bound_cloud_missing_peer_preserves_established_owner_without_transfer_authority(
    tmp_path: Path, role: str
) -> None:
    from grpc import StatusCode
    from test_vm_ha_cloud import _request_error
    from test_vm_ha_controller import _reconciled, _snapshot

    from nebius_vpngw.agent.vm_ha_controller import (
        ConfiguredRole,
        ControllerCheckpoint,
        HAState,
        VMHAController,
    )
    from nebius_vpngw.deploy.vm_ha_cloud import VMHACloudAdapter

    binding = VMHARuntimeBinding.model_validate(_runtime_config(tmp_path)["runtime_binding"])
    local = next(node for node in binding.nodes if node.role.value == role)
    peer = next(node for node in binding.nodes if node.node_id != local.node_id)
    owner = AllocationOwner(local.compute_id, local.network_interface_name)
    mutations: list[object] = []
    allocation_reads: list[str] = []

    def allocation(allocation_id: str) -> ObservedAllocation:
        allocation_reads.append(allocation_id)
        return observed.allocation(
            id=allocation_id,
            family="ipv4_private",
            state="ASSIGNED",
            owner=(owner.instance_id, owner.network_interface_name),
        )

    def instance(instance_id: str) -> ObservedInstance:
        if instance_id == peer.compute_id:
            raise _request_error(StatusCode.NOT_FOUND)
        assert instance_id == local.compute_id
        return observed.instance(
            id=instance_id,
            resource_version=7,
            interfaces=(
                observed.nic(
                    name=local.network_interface_name,
                    allocation_id="primary-a",
                    aliases=(binding.shared_allocation_id,),
                ),
            ),
        )

    adapter = VMHACloudAdapter(
        instance_reader=instance,
        allocation_reader=allocation,
        instance_stopper=lambda *args: mutations.append(args),
        alias_allocation_setter=lambda *args: mutations.append(args),
    )
    runtime = BoundCloudRuntime(binding, local, peer, adapter)
    cloud = runtime.observe()
    assert allocation_reads == [binding.shared_allocation_id] * 2
    assert cloud.local_attachment_exact(local.node_id)
    assert cloud.former_owner_compute_state is ComputeState.UNKNOWN
    assert not cloud.transfer_complete(local.node_id)
    snapshot = _snapshot(
        local_node_id=local.node_id,
        peer_node_id=peer.node_id,
        configured_role=ConfiguredRole(role),
        peer_heartbeat=None,
        peer_received_at=None,
        cloud=cloud,
        data_plane_mode=DataPlaneMode.ACTIVE,
    )
    snapshot = replace(snapshot, routes_reconciled_context=_reconciled(snapshot))
    checkpoint = ControllerCheckpoint(
        state=HAState.ACTIVE, established_ownership_context=snapshot.ownership_context
    )
    controller = VMHAController(peer_timeout_seconds=10, suspicion_seconds=5)
    decision = controller.decide(snapshot, checkpoint)
    assert decision.state is HAState.DEGRADED
    assert decision.reasons == ("peer-generation-unavailable",)
    assert decision.forwarding_enabled
    assert decision.action is None

    # Even exact local ownership cannot turn absence into takeover fencing.
    takeover = controller.decide(
        snapshot, replace(checkpoint, suspect_since=90.0, suspicion_boot_id=snapshot.boot_id)
    )
    assert not takeover.forwarding_enabled
    assert takeover.action is not None
    assert takeover.action.kind is ActionKind.DISABLE_ACTIVE
    action = ControllerAction(
        kind=ActionKind.CONFIRM_CANDIDATE_OWNERSHIP,
        operation_id="missing-peer-transfer",
        ownership_epoch="7",
        boot_id=snapshot.boot_id,
        target_node_id=local.node_id,
        allocation_id=cloud.allocation_id,
        generation_id=snapshot.local_generation_id,
        digests=snapshot.local_digests,
    )
    with pytest.raises(RuntimeError, match="former-owner fencing"):
        runtime.confirm_candidate(action)
    with pytest.raises(RuntimeError, match="not STOPPED"):
        runtime.detach_former(replace(action, kind=ActionKind.DETACH_FORMER_ATTACHMENT))
    assert mutations == []


def _runtime_config(tmp_path: Path) -> dict[str, object]:
    static_json = "[]"
    bgp_json = "[]"
    target = VMHARouteTarget(
        project_id="project-a",
        network_id="network-a",
        workload_subnet_id="subnet-a",
        route_table_id="route-table-a",
    )
    credentials_path = _private_file(tmp_path / "credentials.json", "{}")
    binding = {
        "cluster_id": "cluster-a",
        "shared_allocation_id": "allocation-a",
        "nodes": [
            {
                "node_id": "node-a",
                "role": "active",
                "compute_id": "compute-a",
                "network_interface_name": "eth0",
                "peer_endpoint": "127.0.0.1:9443",
                "nebius_credentials_path": credentials_path,
            },
            {
                "node_id": "node-b",
                "role": "passive",
                "compute_id": "compute-b",
                "network_interface_name": "eth0",
                "peer_endpoint": "127.0.0.1:9444",
                "nebius_credentials_path": credentials_path,
            },
        ],
        "route_targets": [target.model_dump(mode="json")],
        "route_runtime_id": VMHARuntimeBinding.derive_route_runtime_id(
            "cluster-a", "allocation-a", (target,)
        ),
        "generation_id": "a" * 64,
        "configuration_digest": "a" * 64,
        "static_routes_digest": hashlib.sha256(static_json.encode()).hexdigest(),
        "bgp_policy_digest": hashlib.sha256(bgp_json.encode()).hexdigest(),
    }
    return {
        "cluster_id": "cluster-a",
        "node": {"node_id": "node-a", "role": "active"},
        "generation": {
            "generation_id": "a" * 64,
            "digests": {
                "configuration": "a" * 64,
                "static_routes": binding["static_routes_digest"],
                "bgp_policy": binding["bgp_policy_digest"],
            },
            "logical_manifests": {
                "static_routes_json": static_json,
                "bgp_policy_json": bgp_json,
            },
        },
        "readiness": {
            "generation_id": "a" * 64,
            "digests": {
                "configuration": "a" * 64,
                "static_routes": binding["static_routes_digest"],
                "bgp_policy": binding["bgp_policy_digest"],
            },
            "required_node_ids": ["node-a", "node-b"],
        },
        "runtime_binding": binding,
    }


def test_default_gateway_factory_builds_every_runtime_port_and_closes_one_sdk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sdk = FakeSDK()
    built_paths: list[str] = []

    def build(*, credentials_file_name: str) -> FakeSDK:
        built_paths.append(credentials_file_name)
        return sdk

    monkeypatch.setattr(sdk_module, "build_credentials_file_sdk", build)
    with patch.object(NebiusClient, "open", wraps=NebiusClient.open) as gateway:
        ports = build_runtime_ports(
            _runtime_config(tmp_path),
            state_dir=tmp_path / "state",
            replay_store=MemoryReplayStore(),
            credential_bundle_factory=_fake_credential_bundle,
            route_backend_factory=lambda _services: FakeRouteBackend(),
            data_plane_factory=FakeDataPlane,
        )

    gateway.assert_called_once()
    assert not hasattr(gateway.call_args.args[0], "sdk_factory")
    assert built_paths == [ports.local.nebius_credentials_path]
    assert set(ports.providers()) == {
        "peer",
        "readiness",
        "cloud",
        "data_plane",
        "routes",
        "route_refresh_required",
        "established_routes",
        "pending_route_mutation",
    }
    assert set(ports.handlers()) == set(ActionKind)
    assert ports.local.node_id == "node-a"
    assert ports.peer.node_id == "node-b"
    ports.close()
    ports.close()
    assert sdk.close_calls == 1


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_static_cleanup_admission_uses_one_remaining_cloud_budget(tmp_path, monkeypatch):
    from nebius_vpngw.agent.vm_ha import runtime, tunnel_runtime
    from nebius_vpngw.deploy.vm_ha_cloud import vm_ha_request_kwargs

    config = _runtime_config(tmp_path)
    manifest = json.dumps([{"connection": "site", "remote_prefixes": ["10.1.0.0/16"]}])
    digest = hashlib.sha256(manifest.encode()).hexdigest()
    config["generation"]["logical_manifests"]["static_routes_json"] = manifest
    config["generation"]["digests"]["static_routes"] = digest
    config["readiness"]["digests"]["static_routes"] = digest
    config["runtime_binding"]["static_routes_digest"] = digest
    ports = build_runtime_ports(
        config,
        state_dir=tmp_path,
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        candidate_preparer=lambda: None,
    )
    now = [0.0]
    monkeypatch.setattr(runtime.time, "monotonic", lambda: now[0])
    # Exercise production callback wiring; isolate file/kernel proof already
    # covered by the native activation and exact teardown cases.
    monkeypatch.setattr(
        tunnel_runtime, "reconcile_inactive_static", lambda *a, **kw: kw["permitted"](30.0)
    )
    budgets = []

    def observe():
        for _ in range(4):
            budgets.append(vm_ha_request_kwargs()["timeout"])
            now[0] += 11
        raise AssertionError("cloud reads exceeded their cumulative budget")

    monkeypatch.setattr(ports.cloud, "observe", observe)
    action = ControllerAction(
        ActionKind.PREPARE_CANDIDATE_DATAPLANE,
        "prepare",
        "boot-a",
        "node-a",
        "allocation-a",
        "42",
        "a" * 64,
        DigestSet(**config["generation"]["digests"]),
    )
    try:
        with pytest.raises(TimeoutError, match="observation deadline"):
            ports.data_plane.inactive_static_reconciler(action, True)
        assert budgets == [30.0, 19.0, 8.0]
        assert vm_ha_request_kwargs()["timeout"] == 30.0  # Context released on failure.
    finally:
        ports.close()


@pytest.mark.parametrize(
    "former_state", [ComputeState.RUNNING, ComputeState.STOPPING, ComputeState.STOPPED]
)
@pytest.mark.parametrize(
    "invalid",
    [None, "forwarding", "guard-boot", "action-epoch", "foreign-owner", "unknown-attachment"],
)
@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_static_local_cleanup_is_independent_of_former_owner_liveness(
    tmp_path, monkeypatch, former_state, invalid
):
    from nebius_vpngw.agent.vm_ha import tunnel_runtime

    config = _runtime_config(tmp_path)
    config["node"] = {"node_id": "node-b", "role": "passive"}
    manifest = json.dumps([{"connection": "site", "remote_prefixes": ["10.1.0.0/16"]}])
    digest = hashlib.sha256(manifest.encode()).hexdigest()
    config["generation"]["logical_manifests"]["static_routes_json"] = manifest
    config["generation"]["digests"]["static_routes"] = digest
    config["readiness"]["digests"]["static_routes"] = digest
    config["runtime_binding"]["static_routes_digest"] = digest
    ports = build_runtime_ports(
        config,
        state_dir=tmp_path,
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        candidate_preparer=lambda: None,
        runner=lambda _argv, _timeout: CommandResult(0, "1" if invalid == "forwarding" else "0"),
    )
    guard = {
        "schema": "nebius-vpngw/vm-ha-status-v1",
        "guard_boot_id": "old-boot" if invalid == "guard-boot" else "boot-b",
        "data_plane_mode": "blocked",
    }
    state = {
        "schema": "nebius-vpngw/vm-ha-data-plane-v1",
        "boot_id": "boot-b",
        "mode": "blocked",
    }
    (tmp_path / "guard.json").write_text(json.dumps(guard))
    (tmp_path / "data-plane.json").write_text(json.dumps(state))
    observation = CloudObservation(
        authoritative=invalid != "unknown-attachment",
        allocation_id="allocation-a",
        observed_owner_node_id="foreign" if invalid == "foreign-owner" else "node-a",
        former_owner_node_id="node-a",
        former_owner_compute_state=former_state,
        former_attachment_absent=False,
        former_attachment_exact=True,
        candidate_attachment_exact=False,
        candidate_attachment_absent=True,
        ownership_re_read_exact=False,
        ownership_epoch="3",
    )
    monkeypatch.setattr(ports.cloud, "observe", lambda: observation)
    outcomes = []

    def check_cleanup(_cfg, _directory, _authority, *, candidate, permitted, **_kwargs):
        assert candidate is False
        # Exercise the real factory callback and its complete revalidation, with
        # no kernel mutation or implicit promotion from attachment geometry.
        outcomes.append(permitted(time.monotonic() + 30))

    monkeypatch.setattr(tunnel_runtime, "reconcile_inactive_static", check_cleanup)
    action = ControllerAction(
        ActionKind.ENTER_PASSIVE,
        "passive-cleanup",
        "boot-b",
        "node-b",
        "allocation-a",
        "stale-epoch" if invalid == "action-epoch" else "3",
        "a" * 64,
        DigestSet(**config["generation"]["digests"]),
    )
    try:
        ports.data_plane.inactive_static_reconciler(action, False)
        assert outcomes == [invalid is None]
        if former_state is not ComputeState.RUNNING:
            assert not observation.passive_attachment_exact("node-b", "node-a")
        assert not observation.transfer_complete("node-b")
    finally:
        ports.close()


def test_malformed_production_binding_overwrites_stale_verified_identity(
    tmp_path: Path,
) -> None:
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    identity_path = state_dir / "runtime-identity.json"
    identity_path.write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-runtime-identity-v1",
                "state": "verified",
                "reason": "exact-current-boot",
                "boot_id": "boot-a",
            }
        ),
        encoding="utf-8",
    )
    identity_path.chmod(0o600)
    config = _runtime_config(tmp_path)
    runtime_binding = dict(config["runtime_binding"])  # type: ignore[arg-type]
    runtime_binding["nebius_project_id"] = "project-a"
    config["runtime_binding"] = runtime_binding
    sdk_calls = 0

    def sdk_factory(**_kwargs: object) -> FakeSDK:
        nonlocal sdk_calls
        sdk_calls += 1
        return FakeSDK()

    with (
        pytest.raises(ValueError, match="complete or legacy"),
        patch("nebius_vpngw.nebius.sdk.build_credentials_file_sdk", side_effect=sdk_factory),
    ):
        build_runtime_ports(
            config,
            state_dir=state_dir,
            replay_store=MemoryReplayStore(),
            credential_bundle_factory=_fake_credential_bundle,
            route_backend_factory=lambda _services: FakeRouteBackend(),
            data_plane_factory=FakeDataPlane,
            boot_id="boot-a",
        )

    assert sdk_calls == 0
    assert runtime_identity_public_status(state_dir=state_dir, current_boot_id="boot-a") == {
        "state": "blocked",
        "reason": "identity-proof-pending",
    }


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_legacy_production_binding_requires_apply_before_bundle_validation(
    tmp_path: Path,
) -> None:
    bundle_calls = 0

    def credential_bundle_factory(
        _binding: VMHARuntimeBinding, _node: object
    ) -> FakeCredentialBundle:
        nonlocal bundle_calls
        bundle_calls += 1
        return FakeCredentialBundle()

    with pytest.raises(RuntimeError, match="migration-required"):
        build_runtime_ports(
            _runtime_config(tmp_path),
            state_dir=tmp_path / "state",
            replay_store=MemoryReplayStore(),
            credential_bundle_factory=credential_bundle_factory,
            route_backend_factory=lambda _services: FakeRouteBackend(),
            data_plane_factory=FakeDataPlane,
            boot_id="boot-a",
        )

    assert bundle_calls == 0
    assert runtime_identity_public_status(
        state_dir=tmp_path / "state", current_boot_id="boot-a"
    ) == {"state": "migration-required", "reason": "apply-required"}


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_factory_requires_export_observation_for_disabled_only_bgp_policy(
    tmp_path: Path,
) -> None:
    config = _runtime_config(tmp_path)
    bgp_json = json.dumps(
        [{"connection": "site-a", "remote_prefixes": ["10.10.0.0/24"]}],
        sort_keys=True,
        separators=(",", ":"),
    )
    bgp_digest = hashlib.sha256(bgp_json.encode()).hexdigest()
    generation = config["generation"]
    readiness = config["readiness"]
    binding = config["runtime_binding"]
    assert isinstance(generation, dict)
    assert isinstance(readiness, dict)
    assert isinstance(binding, dict)
    generation["logical_manifests"]["bgp_policy_json"] = bgp_json
    generation["digests"]["bgp_policy"] = bgp_digest
    readiness["digests"]["bgp_policy"] = bgp_digest
    binding["bgp_policy_digest"] = bgp_digest
    config["gateway"] = {"local_prefixes": ["10.96.0.0/13"]}
    config["connections"] = [
        {
            "name": "site-a",
            "routing_mode": "bgp",
            "tunnels": [{"inner_remote_ip": "169.254.10.2", "ha_role": "disable"}],
        }
    ]
    captured: dict[str, object] = {}

    def data_plane_factory(**kwargs: object) -> FakeDataPlane:
        captured.update(kwargs)
        return FakeDataPlane()

    ports = build_runtime_ports(
        config,
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=data_plane_factory,
    )

    assert captured["configured_bgp_sessions"] == frozenset()
    assert captured["expected_bgp_exports"] == {}
    assert captured["bgp_export_observation_required"] is True
    assert captured["materialization_path"] == tmp_path / "state" / "materialization.json"
    ports.close()


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_route_plan_retypes_exact_owned_migration_route_for_new_generation(
    tmp_path: Path,
) -> None:
    config = _runtime_config(tmp_path)
    static_json = json.dumps(
        [{"connection": "site-a", "remote_prefixes": ["10.20.0.0/16"]}],
        sort_keys=True,
        separators=(",", ":"),
    )
    generation = config["generation"]
    readiness = config["readiness"]
    runtime_binding = config["runtime_binding"]
    assert isinstance(generation, dict)
    assert isinstance(readiness, dict)
    assert isinstance(runtime_binding, dict)
    manifests = generation["logical_manifests"]
    digests = generation["digests"]
    assert isinstance(manifests, dict)
    assert isinstance(digests, dict)
    static_digest = hashlib.sha256(static_json.encode()).hexdigest()
    manifests["static_routes_json"] = static_json
    digests["static_routes"] = static_digest
    readiness_digests = readiness["digests"]
    assert isinstance(readiness_digests, dict)
    readiness_digests["static_routes"] = static_digest
    runtime_binding["static_routes_digest"] = static_digest
    target = VMHARouteTarget.model_validate(runtime_binding["route_targets"][0])
    runtime_binding["migration_routes"] = [
        {
            "allocation_id": "allocation-a",
            "name": "vpngw-10.20.0.0-16",
            "prefix": "10.20.0.0/16",
            "resource_revision": "7",
            "route_id": "route-old",
            "route_target": target.model_dump(mode="json"),
        }
    ]

    class ExactMigrationRouteBackend(FakeRouteBackend):
        def __init__(self) -> None:
            super().__init__()
            self.successor = False

        def verify_migration_route(self, _binding: object) -> bool:
            if self.successor:
                raise AssertionError("the superseded migration revision must not be rechecked")
            return True

        def verify_migration_successor(self, _binding: object, _ownership: object) -> bool:
            return self.successor

        def list_routes(self, _target, ownership):
            owner = ownership.get("route-old")
            if owner is None:
                return ()
            return (
                ManagedRouteSnapshot(
                    route_id="route-old",
                    prefix="10.20.0.0/16",
                    allocation_id="allocation-a",
                    ownership=owner,
                ),
            )

    backend = ExactMigrationRouteBackend()
    ports = build_runtime_ports(
        config,
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: backend,
        data_plane_factory=FakeDataPlane,
    )
    ports.routes.store.save_ledger(
        {
            "route-old": ManagedRouteOwnership(
                "cluster-a",
                ManagedRouteKind.BGP,
                target,
            )
        }
    )
    ownership = VerifiedAllocationOwnership(
        cluster_id="cluster-a",
        candidate_node_id="node-a",
        observed_owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
    )

    plan = ports.routes._plan(
        ownership,
        RouteTransitionState(0.0),
        prepare_authority=True,
    )

    assert plan.mutations == ()
    assert plan.blocked_reasons == ()
    assert ports.routes.store.load_ledger()["route-old"] == ManagedRouteOwnership(
        "cluster-a",
        ManagedRouteKind.STATIC,
        target,
    )
    backend.successor = True
    replay = ports.routes._plan(
        ownership,
        RouteTransitionState(0.0),
        prepare_authority=True,
    )
    assert replay.mutations == ()
    assert replay.blocked_reasons == ()
    ports.close()


@pytest.mark.parametrize("desired_kind", [ManagedRouteKind.STATIC, ManagedRouteKind.BGP])
@pytest.mark.parametrize("outcome", ["complete", "compensated", "ledger-crash"])
@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_route_kind_change_preserves_cloud_authority_until_replacement(
    tmp_path: Path, monkeypatch, desired_kind: ManagedRouteKind, outcome: str
) -> None:
    config = _runtime_config(tmp_path)
    old_kind = (
        ManagedRouteKind.BGP if desired_kind is ManagedRouteKind.STATIC else ManagedRouteKind.STATIC
    )
    manifest_key = "static_routes" if desired_kind is ManagedRouteKind.STATIC else "bgp_policy"
    static_json = json.dumps(
        [{"connection": "site-a", "remote_prefixes": ["10.20.0.0/16"]}],
        sort_keys=True,
        separators=(",", ":"),
    )
    static_digest = hashlib.sha256(static_json.encode()).hexdigest()
    config["generation"]["logical_manifests"][manifest_key + "_json"] = static_json
    config["generation"]["digests"][manifest_key] = static_digest
    config["readiness"]["digests"][manifest_key] = static_digest
    config["runtime_binding"][manifest_key + "_digest"] = static_digest
    target = VMHARouteTarget.model_validate(config["runtime_binding"]["route_targets"][0])
    config["runtime_binding"]["migration_routes"] = [
        {
            "allocation_id": "allocation-a",
            "name": "vpngw-10.20.0.0-16",
            "prefix": "10.20.0.0/16",
            "resource_revision": "7",
            "route_id": "route-old",
            "route_target": target.model_dump(mode="json"),
        }
    ]

    if desired_kind is ManagedRouteKind.BGP:
        config["gateway"] = {"local_prefixes": ["10.96.0.0/13"]}
        config["connections"] = [
            {
                "name": "site-a",
                "routing_mode": "bgp",
                "tunnels": [
                    {"name": "peer", "inner_remote_ip": "169.254.10.2", "ha_role": "active"}
                ],
            }
        ]

    class CloudAuthorityBackend(NebiusSDKRouteBackend):
        def __init__(self) -> None:
            super().__init__(None)
            self.route = observed_sdk.route_message(
                id="route-old",
                name="vpngw-10.20.0.0-16",
                parent_id=target.route_table_id,
                resource_version=7,
                labels=self._authority_labels(
                    cluster_id="cluster-a",
                    allocation_id="allocation-a",
                    route_target=target,
                    route_kind=old_kind,
                ),
                destination="10.20.0.0/16",
                allocation_id="allocation-a",
                state=None,
            )

        def verify_target(self, observed: VMHARouteTarget) -> None:
            assert observed == target

        def _raw_routes(self, table: str, **_kwargs: object) -> tuple[ObservedRoute, ...]:
            assert table == target.route_table_id
            return (observations.route(self.route, retain_source=True),)

        def apply_mutation(self, mutation: RouteMutation) -> str:
            # The API effect is simulated; all planning and cloud/local authority
            # comparisons use the actual SDK backend, not a ledger-derived fake.
            if self.route.metadata.id == "route-new":
                return "route-new"
            assert mutation.rollback == self._rollback_snapshot(
                observations.route(self.route), target
            )
            assert mutation.kind is RouteMutationKind.REPLACE
            if outcome == "compensated":
                self.route.metadata.id = "route-restored"
                raise RouteReplacementCompensated("route-restored")
            self.route.metadata.id = "route-new"
            self.route.metadata.labels = self._authority_labels(
                cluster_id=mutation.cluster_id,
                allocation_id=mutation.allocation_id,
                route_target=target,
                route_kind=mutation.route_kind,
            )
            return "route-new"

    backend = CloudAuthorityBackend()
    ports = build_runtime_ports(
        config,
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: backend,
        data_plane_factory=FakeDataPlane,
    )
    if desired_kind is ManagedRouteKind.BGP:
        observed = replace(
            ports.routes.data_plane.observe(),
            configured_bgp_sessions=frozenset({"peer"}),
            established_bgp_sessions=frozenset({"peer"}),
            learned_bgp_prefixes=frozenset({"10.20.0.0/16"}),
            usable_xfrm_prefixes=frozenset({"10.20.0.0/16"}),
            observed_bgp_policy_digest=ports.routes.expected_import_policy_digest,
        )
        monkeypatch.setattr(ports.routes.data_plane, "observe", lambda: observed)
    old_owner = ManagedRouteOwnership("cluster-a", old_kind, target)
    ports.routes.store.save_ledger({"route-old": old_owner})
    ownership = VerifiedAllocationOwnership("cluster-a", "node-a", "node-a", "allocation-a", "7")

    plan = ports.routes._plan(ownership, RouteTransitionState(0.0), prepare_authority=True)

    assert plan.blocked_reasons == ()
    assert len(plan.mutations) == 1
    mutation = plan.mutations[0]
    assert mutation.kind is RouteMutationKind.REPLACE
    assert mutation.route_kind is desired_kind
    assert ports.routes.store.load_ledger() == {"route-old": old_owner}
    assert backend.route.metadata.labels[backend._AUTHORITY_KIND_LABEL] == old_kind.value
    context = RouteReconciliationContext(
        operation_id="route-op",
        cluster_id="cluster-a",
        owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
        generation_id="a" * 64,
        configuration_digest="a" * 64,
        static_routes_digest=ports.binding.static_routes_digest,
        bgp_policy_digest=ports.binding.bgp_policy_digest,
        ownership_incarnation=2,
    )
    ports.routes.store.save_pending_mutation(mutation, context)
    if outcome == "compensated":
        with pytest.raises(RuntimeError, match="exactly compensated"):
            ports.routes._apply_mutation(mutation, ports.routes.store.load_ledger())
        assert ports.routes.store.load_ledger() == {"route-restored": old_owner}
        assert ports.routes.store.load_pending_mutation() is not None
        assert backend.route.metadata.labels[backend._AUTHORITY_KIND_LABEL] == old_kind.value
        # Replay after committing the restored identity retains the predecessor kind.
        ports.routes._record_compensated_route(
            mutation, "route-restored", ports.routes.store.load_ledger()
        )
        assert len(backend.list_routes(target, ports.routes.store.load_ledger())) == 1
        ports.close()
        return
    if outcome == "ledger-crash":
        with monkeypatch.context() as patch:

            def crash(_ledger):
                raise OSError("test ledger crash")

            patch.setattr(ports.routes.store, "save_ledger", crash)
            with pytest.raises(OSError, match="test ledger crash"):
                ports.routes._apply_mutation(mutation, ports.routes.store.load_ledger())
        assert ports.routes.store.load_ledger() == {"route-old": old_owner}
        assert ports.routes.store.load_pending_mutation() is not None
    ports.routes._apply_mutation(mutation, ports.routes.store.load_ledger())

    assert ports.routes.store.load_ledger() == {
        "route-new": ManagedRouteOwnership("cluster-a", desired_kind, target)
    }
    assert ports.routes.store.load_pending_mutation() is None
    assert backend.route.metadata.labels[backend._AUTHORITY_KIND_LABEL] == desired_kind.value
    assert ports.routes._plan(ownership, RouteTransitionState(0.0)).mutations == ()
    ports.close()


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_route_plan_retires_only_backend_proven_absent_ledger_identity(
    tmp_path: Path,
) -> None:
    config = _runtime_config(tmp_path)
    runtime_binding = config["runtime_binding"]
    assert isinstance(runtime_binding, dict)
    target = VMHARouteTarget.model_validate(runtime_binding["route_targets"][0])

    class AbsentLedgerBackend(FakeRouteBackend):
        def __init__(self) -> None:
            super().__init__()
            self.synchronized: dict[str, ManagedRouteOwnership] | None = None

        def stably_absent_ledger_route_ids(
            self,
            ownership: dict[str, ManagedRouteOwnership],
        ) -> frozenset[str]:
            assert set(ownership) == {"route-obsolete"}
            return frozenset({"route-obsolete"})

        def synchronize_authority_labels(
            self,
            ownership: dict[str, ManagedRouteOwnership],
        ) -> None:
            self.synchronized = dict(ownership)

    backend = AbsentLedgerBackend()
    ports = build_runtime_ports(
        config,
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: backend,
        data_plane_factory=FakeDataPlane,
    )
    ports.routes.store.save_ledger(
        {
            "route-obsolete": ManagedRouteOwnership(
                "cluster-a",
                ManagedRouteKind.STATIC,
                target,
            )
        }
    )
    ownership = VerifiedAllocationOwnership(
        cluster_id="cluster-a",
        candidate_node_id="node-a",
        observed_owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
    )

    ports.routes._plan(
        ownership,
        RouteTransitionState(0.0),
        prepare_authority=True,
    )

    assert ports.routes.store.load_ledger() == {}
    assert backend.synchronized == {}
    ports.close()


@pytest.mark.parametrize("conflict", ["cluster", "target"])
@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_route_plan_never_retypes_foreign_migration_authority(
    tmp_path: Path,
    conflict: str,
) -> None:
    config = _runtime_config(tmp_path)
    static_json = json.dumps(
        [{"connection": "site-a", "remote_prefixes": ["10.20.0.0/16"]}],
        sort_keys=True,
        separators=(",", ":"),
    )
    generation = config["generation"]
    readiness = config["readiness"]
    runtime_binding = config["runtime_binding"]
    assert isinstance(generation, dict)
    assert isinstance(readiness, dict)
    assert isinstance(runtime_binding, dict)
    manifests = generation["logical_manifests"]
    digests = generation["digests"]
    assert isinstance(manifests, dict)
    assert isinstance(digests, dict)
    static_digest = hashlib.sha256(static_json.encode()).hexdigest()
    manifests["static_routes_json"] = static_json
    digests["static_routes"] = static_digest
    readiness_digests = readiness["digests"]
    assert isinstance(readiness_digests, dict)
    readiness_digests["static_routes"] = static_digest
    runtime_binding["static_routes_digest"] = static_digest
    target = VMHARouteTarget.model_validate(runtime_binding["route_targets"][0])
    runtime_binding["migration_routes"] = [
        {
            "allocation_id": "allocation-a",
            "name": "vpngw-10.20.0.0-16",
            "prefix": "10.20.0.0/16",
            "resource_revision": "7",
            "route_id": "route-old",
            "route_target": target.model_dump(mode="json"),
        }
    ]
    foreign_target = (
        target.model_copy(update={"route_table_id": "route-table-foreign"})
        if conflict == "target"
        else target
    )
    ports = build_runtime_ports(
        config,
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    original = ManagedRouteOwnership(
        "cluster-foreign" if conflict == "cluster" else "cluster-a",
        ManagedRouteKind.BGP,
        foreign_target,
    )
    ports.routes.store.save_ledger({"route-old": original})
    ownership = VerifiedAllocationOwnership(
        cluster_id="cluster-a",
        candidate_node_id="node-a",
        observed_owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
    )

    with pytest.raises(RuntimeError, match="conflicts with the durable ledger"):
        ports.routes._plan(
            ownership,
            RouteTransitionState(0.0),
            prepare_authority=True,
        )

    assert ports.routes.store.load_ledger()["route-old"] == original
    ports.close()


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_factory_connects_to_runtime_ip_but_authenticates_stable_node_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    observed: dict[str, object] = {}

    class FakeTransport:
        def __init__(self, tls: object, **kwargs: object) -> None:
            observed["server_hostname"] = tls.server_hostname  # type: ignore[attr-defined]
            observed.update(kwargs)

        def send(self, _heartbeat: object) -> None:
            return None

        def receive(self, *, timeout_seconds: float) -> object:
            del timeout_seconds
            raise AssertionError("transport receive is not part of this construction test")

    monkeypatch.setattr(
        "nebius_vpngw.agent.vm_ha.runtime.MutualTLSPeerTransport",
        FakeTransport,
    )
    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )

    assert observed["peer_host"] == "127.0.0.1"
    assert observed["server_hostname"] == "node-b"
    assert observed["expected_peer_node_id"] == "node-b"
    ports.close()


def _heartbeat_observation(ports, now, **changes):
    from tests.unit.test_vm_ha_controller import _snapshot

    from nebius_vpngw.agent.vm_ha_controller import ConfiguredRole

    snapshot = _snapshot(
        now=now,
        boot_id="boot-a",
        cluster_id=ports.binding.cluster_id,
        local_node_id=ports.local.node_id,
        peer_node_id=ports.peer.node_id,
        configured_role=ConfiguredRole(ports.local.role.value),
        local_generation_id=ports.binding.generation_id,
        local_digests=DigestSet(
            ports.binding.configuration_digest,
            ports.binding.static_routes_digest,
            ports.binding.bgp_policy_digest,
        ),
        cloud=CloudObservation(
            authoritative=True,
            allocation_id=ports.binding.shared_allocation_id,
            observed_owner_node_id=ports.local.node_id,
            former_owner_node_id=ports.peer.node_id,
            former_owner_compute_state=ComputeState.STOPPED,
            former_attachment_absent=True,
            candidate_attachment_exact=True,
            ownership_re_read_exact=True,
            ownership_epoch="7",
        ),
        data_plane_mode=DataPlaneMode.ACTIVE,
    )
    return replace(snapshot, **changes)


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_ports_emit_secret_free_fresh_heartbeat_and_restore_shutdown_guard(
    tmp_path: Path,
) -> None:
    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        mtls_snapshot_provider=_fake_mtls_snapshot,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    ports.cloud.observe = lambda: CloudObservation(
        authoritative=True,
        allocation_id="allocation-a",
        observed_owner_node_id="node-a",
        former_owner_node_id="node-b",
        former_owner_compute_state=ComputeState.STOPPED,
        former_attachment_absent=True,
        candidate_attachment_exact=True,
        ownership_re_read_exact=True,
        ownership_epoch="7",
    )
    ports.routes.readiness = lambda: LocalReadiness(
        True, True, True, True, serving_ready=True, protection_ready=True
    )
    ports.data_plane.current = DataPlaneMode.ACTIVE  # type: ignore[attr-defined]

    snapshot = _heartbeat_observation(
        ports,
        10.0,
        cloud=ports.cloud.observe(),
        readiness=ports.routes.readiness(),
        data_plane_mode=ports.data_plane.mode(),
    )
    ports.cloud.observe = lambda: pytest.fail("heartbeat must not repeat cloud observation")
    ports.routes.readiness = lambda: pytest.fail("heartbeat must not repeat readiness observation")
    heartbeat = ports.heartbeat(
        boot_id="boot-a",
        sequence=4,
        clock=10.0,
        snapshot=snapshot,
        local_readiness=snapshot.readiness,
        evidence=HeartbeatEvidence(state="healthy", cloud_status="complete", cloud_age_seconds=0),
    )
    ports.install_shutdown_guard(boot_id="boot-a")

    assert heartbeat.node_id == "node-a"
    assert heartbeat.sequence == 4
    assert heartbeat.observed_owner_id == "node-a"
    assert heartbeat.mtls_epoch == 1
    assert heartbeat.certificate_fingerprint == "d" * 64
    assert heartbeat.promotion_ready is True
    assert "credentials" not in heartbeat.to_dict()
    assert ports.data_plane.mode() is DataPlaneMode.BLOCKED
    ports.close()


@pytest.mark.parametrize(
    ("former_exact", "candidate_absent", "promotion_ready"),
    ((True, True, True), (False, True, False), (True, False, False)),
)
@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_passive_heartbeat_reports_role_neutral_exact_standby_readiness(
    tmp_path: Path,
    former_exact: bool,
    candidate_absent: bool,
    promotion_ready: bool,
) -> None:
    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        mtls_snapshot_provider=_fake_mtls_snapshot,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    ports.cloud.observe = lambda: CloudObservation(
        authoritative=True,
        allocation_id="allocation-a",
        observed_owner_node_id="node-b",
        former_owner_node_id="node-b",
        former_owner_compute_state=ComputeState.RUNNING,
        former_attachment_absent=False,
        candidate_attachment_exact=False,
        ownership_re_read_exact=False,
        ownership_epoch="7",
        former_attachment_exact=former_exact,
        candidate_attachment_absent=candidate_absent,
    )
    ports.routes.readiness = lambda: LocalReadiness(
        True, True, True, True, serving_ready=True, protection_ready=True
    )
    ports.data_plane.current = DataPlaneMode.PASSIVE  # type: ignore[attr-defined]

    heartbeat = ports.heartbeat(
        boot_id="boot-a",
        sequence=5,
        clock=11.0,
        local_readiness=LocalReadiness(True, True, True, True, protection_ready=True),
        evidence=HeartbeatEvidence(state="healthy", cloud_status="complete", cloud_age_seconds=0),
        snapshot=_heartbeat_observation(
            ports,
            11.0,
            cloud=ports.cloud.observe(),
            readiness=ports.routes.readiness(),
            data_plane_mode=ports.data_plane.mode(),
        ),
    )

    assert heartbeat.promotion_ready is promotion_ready
    assert heartbeat.to_dict()["schema"] == "nebius-vpngw/vm-ha-heartbeat-v7"
    assert heartbeat.auto_healing_policy_state == "blocked"
    ports.close()


@pytest.mark.parametrize(
    "changed",
    [
        "boot_id",
        "cluster_id",
        "local_node_id",
        "peer_node_id",
        "generation",
        "digests",
        "allocation",
        "role",
    ],
)
@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_heartbeat_rejects_observation_from_another_runtime(tmp_path, changed):
    from nebius_vpngw.agent.vm_ha_controller import ConfiguredRole

    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        mtls_snapshot_provider=_fake_mtls_snapshot,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    snapshot = _heartbeat_observation(ports, 10.0)
    if changed == "generation":
        snapshot = replace(snapshot, local_generation_id="f" * 64)
    elif changed == "digests":
        snapshot = replace(snapshot, local_digests=DigestSet("f" * 64, "b" * 64, "c" * 64))
    elif changed == "allocation":
        snapshot = replace(snapshot, cloud=replace(snapshot.cloud, allocation_id="other"))
    elif changed == "role":
        snapshot = replace(snapshot, configured_role=ConfiguredRole.PASSIVE)
    else:
        snapshot = replace(snapshot, **{changed: "other"})
    try:
        with pytest.raises(RuntimeError, match="observation does not match"):
            ports.heartbeat(
                boot_id="boot-a",
                sequence=1,
                clock=10.0,
                snapshot=snapshot,
                local_readiness=snapshot.readiness,
                evidence=HeartbeatEvidence(
                    state="healthy", cloud_status="complete", cloud_age_seconds=0
                ),
            )
    finally:
        ports.close()


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_heartbeat_cannot_turn_unknown_readiness_into_a_healthy_claim(tmp_path):
    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        mtls_snapshot_provider=_fake_mtls_snapshot,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    snapshot = replace(
        _heartbeat_observation(ports, 10.0),
        readiness=LocalReadiness(False, False, False, False, protection_ready=True),
    )
    try:
        heartbeat = ports.heartbeat(
            boot_id="boot-a",
            sequence=1,
            clock=10.0,
            snapshot=snapshot,
            local_readiness=snapshot.readiness,
            evidence=HeartbeatEvidence(
                state="healthy", cloud_status="complete", cloud_age_seconds=0
            ),
        )
        assert not heartbeat.service_healthy
        assert not heartbeat.route_ready
        assert not heartbeat.promotion_ready
    finally:
        ports.close()


@pytest.mark.parametrize("close_fails", [False, True])
def test_factory_failure_closes_sdk_and_never_persists_credentials(
    tmp_path: Path, close_fails: bool
) -> None:
    class ClosingSDK(FakeSDK):
        def sync_close(self) -> None:
            super().sync_close()
            if close_fails:
                raise RuntimeError("fixture cleanup failure")

    sdk = ClosingSDK()

    def fail(_sdk: object) -> FakeRouteBackend:
        raise RuntimeError("fixture backend failure")

    with (
        pytest.raises(RuntimeError, match="backend failure"),
        patch("nebius_vpngw.nebius.sdk.build_credentials_file_sdk", return_value=sdk),
    ):
        build_runtime_ports(
            _runtime_config(tmp_path),
            state_dir=tmp_path / "state",
            replay_store=MemoryReplayStore(),
            credential_bundle_factory=_fake_credential_bundle,
            route_backend_factory=fail,
            data_plane_factory=FakeDataPlane,
        )

    assert sdk.close_calls == 1
    assert not tuple((tmp_path / "state").rglob("private-key.pem"))


def test_factory_rejects_non_private_credential_before_sdk_creation(tmp_path: Path) -> None:
    config = _runtime_config(tmp_path)
    runtime_binding = config["runtime_binding"]
    assert isinstance(runtime_binding, dict)
    nodes = runtime_binding["nodes"]
    assert isinstance(nodes, list)
    node = nodes[0]
    assert isinstance(node, dict)
    credentials_path = node["nebius_credentials_path"]
    assert isinstance(credentials_path, str)
    Path(credentials_path).chmod(0o644)
    calls = 0

    def sdk_factory(**_kwargs: object) -> FakeSDK:
        nonlocal calls
        calls += 1
        return FakeSDK()

    with (
        pytest.raises(ValueError, match="private readable regular file"),
        patch("nebius_vpngw.nebius.sdk.build_credentials_file_sdk", side_effect=sdk_factory),
    ):
        build_runtime_ports(
            config,
            state_dir=tmp_path / "state",
            replay_store=MemoryReplayStore(),
            credential_bundle_factory=_fake_credential_bundle,
            route_backend_factory=lambda _services: FakeRouteBackend(),
            data_plane_factory=FakeDataPlane,
        )

    assert calls == 0


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_enable_accepts_prior_route_operation_only_with_current_exact_authority(
    tmp_path: Path,
) -> None:
    config = _runtime_config(tmp_path)
    ports = build_runtime_ports(
        config,
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    ports.cloud.observe = lambda: CloudObservation(
        authoritative=True,
        allocation_id="allocation-a",
        observed_owner_node_id="node-a",
        former_owner_node_id="node-b",
        former_owner_compute_state=ComputeState.STOPPED,
        former_attachment_absent=True,
        candidate_attachment_exact=True,
        ownership_re_read_exact=True,
        ownership_epoch="7",
    )
    ports.routes.readiness = lambda: LocalReadiness(
        True, True, True, True, serving_ready=True, protection_ready=True
    )
    reconcile_context = RouteReconciliationContext(
        operation_id="route-op",
        cluster_id="cluster-a",
        owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
        generation_id="a" * 64,
        configuration_digest="a" * 64,
        static_routes_digest=ports.binding.static_routes_digest,
        bgp_policy_digest=ports.binding.bgp_policy_digest,
        ownership_incarnation=2,
    )
    current_plan = ports.routes._plan(
        ports.routes._ownership(require_takeover_fence=True),
        ports.routes.store.load_transition(now=0.0),
    )
    ports.routes.store.save_transition(current_plan.next_state)
    ports.routes.store.save_route_reconciliation_receipt(
        {
            "context": reconcile_context.to_dict(),
            "plan_digest": ports.routes._plan_digest(current_plan),
            "schema": "nebius-vpngw/vm-ha-route-reconciliation-receipt-v1",
        }
    )
    enable = ControllerAction(
        ActionKind.ENABLE_ACTIVE,
        "enable-op",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet(
            "a" * 64,
            ports.binding.static_routes_digest,
            ports.binding.bgp_policy_digest,
        ),
        ownership_incarnation=2,
    )

    ports.handlers()[ActionKind.ENABLE_ACTIVE](enable)

    assert ports.data_plane.mode() is DataPlaneMode.ACTIVE
    ports.close()


def test_local_data_plane_guard_is_absolute_bounded_and_fail_closed(tmp_path: Path) -> None:
    calls: list[tuple[tuple[str, ...], float]] = []
    forwarding = "1"

    def runner(argv: tuple[str, ...], timeout: float) -> CommandResult:
        nonlocal forwarding
        calls.append((tuple(argv), timeout))
        if argv[0] == DataPlaneCommandSet().systemctl:
            return CommandResult(0, "active" if "show" in argv else "")
        if argv[0] == "/usr/sbin/swanctl" or "nebius_vpngw.ipsec_observation" in argv:
            if "nebius_vpngw.ipsec_observation" in argv:
                return CommandResult(
                    0, '{"schema":"nebius-vpngw.ipsec-inventory.v1","complete":true,"sas":[]}'
                )
            return CommandResult(0)
        if argv[-1] == "net.ipv4.ip_forward":
            return CommandResult(0, forwarding)
        if argv[-1].startswith("net.ipv4.ip_forward="):
            forwarding = argv[-1].rsplit("=", 1)[-1]
            return CommandResult(0)
        raise AssertionError(argv)

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest="c" * 64,
        runner=runner,
        command_timeout=2.0,
    )
    action = ControllerAction(
        ActionKind.INSTALL_COLD_START_GUARD,
        "guard-op",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )

    runtime.install_guard(action)

    assert runtime.mode() is DataPlaneMode.BLOCKED
    assert all(Path(argv[0]).is_absolute() and timeout == 2.0 for argv, timeout in calls)
    assert calls[0][0][0] == DataPlaneCommandSet().sysctl
    assert any(argv[0] == DataPlaneCommandSet().swanctl for argv, _timeout in calls)
    assert any(
        argv
        == (
            DataPlaneCommandSet().swanctl,
            "--load-conns",
            "--file",
            DataPlaneCommandSet().empty_swanctl_config,
        )
        for argv, _timeout in calls
    )
    assert json.loads((tmp_path / "data-plane.json").read_text())["boot_id"] == "boot-a"
    assert os.stat(tmp_path / "data-plane.json").st_mode & 0o077 == 0


def test_local_data_plane_guard_terminates_each_exact_ike_sa_before_proving_empty(
    tmp_path: Path,
) -> None:
    calls: list[tuple[str, ...]] = []
    forwarding = "1"
    list_count = 0

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        nonlocal forwarding, list_count
        calls.append(tuple(argv))
        if argv[0] == DataPlaneCommandSet().systemctl:
            return CommandResult(0, "active" if "show" in argv else "")
        if argv[-1] == "net.ipv4.ip_forward":
            return CommandResult(0, forwarding)
        if argv[-1].startswith("net.ipv4.ip_forward="):
            forwarding = argv[-1].rsplit("=", 1)[-1]
            return CommandResult(0)
        if argv[0] == DataPlaneCommandSet().swanctl or "nebius_vpngw.ipsec_observation" in argv:
            if "nebius_vpngw.ipsec_observation" in argv:
                list_count += 1
                if list_count == 1:
                    return CommandResult(
                        0,
                        Inventory.from_events(
                            [
                                {"tunnel-a": {"uniqueid": str(uid), "state": "ESTABLISHED"}}
                                for uid in (15, 13)
                            ]
                        ).json(),
                    )
                return CommandResult(
                    0, '{"schema":"nebius-vpngw.ipsec-inventory.v1","complete":true,"sas":[]}'
                )
            if "--terminate" in argv:
                return CommandResult(1)
            return CommandResult(0)
        raise AssertionError(argv)

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest="c" * 64,
        runner=runner,
    )
    action = ControllerAction(
        ActionKind.INSTALL_COLD_START_GUARD,
        "guard-op",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )

    runtime.install_guard(action)

    swanctl_calls = [
        argv
        for argv in calls
        if argv[0] == DataPlaneCommandSet().swanctl or "nebius_vpngw.ipsec_observation" in argv
    ]
    assert swanctl_calls == [
        (
            DataPlaneCommandSet().swanctl,
            "--load-conns",
            "--file",
            DataPlaneCommandSet().empty_swanctl_config,
        ),
        ("/usr/bin/python3", "-m", "nebius_vpngw.ipsec_observation"),
        (
            DataPlaneCommandSet().swanctl,
            "--terminate",
            "--ike-id",
            "15",
            "--timeout",
            "5",
        ),
        (
            DataPlaneCommandSet().swanctl,
            "--terminate",
            "--ike-id",
            "13",
            "--timeout",
            "5",
        ),
        ("/usr/bin/python3", "-m", "nebius_vpngw.ipsec_observation"),
    ]
    assert runtime.mode() is DataPlaneMode.BLOCKED


def test_local_data_plane_guard_stops_booting_strongswan_when_vici_is_not_ready(
    tmp_path: Path,
) -> None:
    calls: list[tuple[str, ...]] = []
    forwarding = "1"
    strongswan_active = True

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        nonlocal forwarding, strongswan_active
        calls.append(tuple(argv))
        if argv[-1] == "net.ipv4.ip_forward":
            return CommandResult(0, forwarding)
        if argv[-1].startswith("net.ipv4.ip_forward="):
            forwarding = argv[-1].rsplit("=", 1)[-1]
            return CommandResult(0)
        if argv[0] == DataPlaneCommandSet().systemctl:
            if argv[1:3] == ("is-active", "--quiet"):
                service = argv[3]
                return CommandResult(0 if service == "strongswan" and strongswan_active else 3)
            if argv[1:3] == ("stop", "strongswan"):
                strongswan_active = False
                return CommandResult(0)
        if argv[0] == DataPlaneCommandSet().swanctl and "--load-conns" in argv:
            return CommandResult(1, "VICI is not ready")
        raise AssertionError(argv)

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest="c" * 64,
        runner=runner,
    )
    action = ControllerAction(
        ActionKind.INSTALL_COLD_START_GUARD,
        "guard-op",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )

    runtime.install_guard(action)

    assert runtime.mode() is DataPlaneMode.BLOCKED
    assert (DataPlaneCommandSet().systemctl, "stop", "strongswan") in calls
    assert not strongswan_active


@pytest.mark.parametrize(
    "observed",
    [
        "not a raw VICI response",
        "list-sa event {tunnel-a {version=2}}\nlist-sas reply {}\n",
        "list-sa event {tunnel-a {uniqueid=7 version=2}}\n"
        "list-sa event {tunnel-b {uniqueid=7 version=2}}\nlist-sas reply {}\n",
    ],
)
def test_local_data_plane_guard_rejects_malformed_ike_sa_observation(
    tmp_path: Path, observed: str
) -> None:
    forwarding = "1"

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        nonlocal forwarding
        if argv[0] == DataPlaneCommandSet().systemctl:
            return CommandResult(0, "active" if "show" in argv else "")
        if argv[-1] == "net.ipv4.ip_forward":
            return CommandResult(0, forwarding)
        if argv[-1].startswith("net.ipv4.ip_forward="):
            forwarding = argv[-1].rsplit("=", 1)[-1]
            return CommandResult(0)
        if argv[0] == DataPlaneCommandSet().swanctl or "nebius_vpngw.ipsec_observation" in argv:
            if "nebius_vpngw.ipsec_observation" in argv:
                return CommandResult(0, observed)
            return CommandResult(0)
        raise AssertionError(argv)

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest="c" * 64,
        runner=runner,
    )
    action = ControllerAction(
        ActionKind.INSTALL_COLD_START_GUARD,
        "guard-op",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )

    with pytest.raises(RuntimeError, match="IKE SA observation is incomplete"):
        runtime.install_guard(action)


def test_local_data_plane_passive_preserves_ready_tunnels_with_forwarding_off(
    tmp_path: Path,
) -> None:
    calls: list[tuple[str, ...]] = []
    forwarding = "1"

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        nonlocal forwarding
        calls.append(tuple(argv))
        if argv[0] == DataPlaneCommandSet().systemctl:
            return CommandResult(0, "active" if "show" in argv else "")
        if argv[-1] == "net.ipv4.ip_forward":
            return CommandResult(0, forwarding)
        if argv[-1].startswith("net.ipv4.ip_forward="):
            forwarding = argv[-1].rsplit("=", 1)[-1]
            return CommandResult(0)
        if argv[0] == "/usr/sbin/swanctl" or "nebius_vpngw.ipsec_observation" in argv:
            return CommandResult(0)
        if argv[0] == DataPlaneCommandSet().python and "nebius_vpngw.ipsec_observation" not in argv:
            return CommandResult(0)
        raise AssertionError(argv)

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest="c" * 64,
        runner=runner,
    )
    action = ControllerAction(
        ActionKind.ENTER_PASSIVE,
        "passive-op",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )

    runtime.enter_passive(action)

    assert runtime.mode() is DataPlaneMode.PASSIVE
    assert forwarding == "0"
    assert (
        DataPlaneCommandSet().python,
        "-m",
        "nebius_vpngw.agent.main",
        "--vm-ha-materialized",
    ) in calls
    assert not any("--terminate" in argv for argv in calls)
    assert (
        DataPlaneCommandSet().systemctl,
        "reload-or-restart",
        "nebius-vpngw-agent",
    ) in calls


@pytest.mark.parametrize("cleanup_failure", [False, True])
def test_static_passive_rearm_finishes_with_no_loaded_connection_or_ike_sa(
    tmp_path: Path,
    cleanup_failure: bool,
) -> None:
    calls: list[tuple[str, ...]] = []
    forwarding = "1"
    ike_ids = [7]
    loaded = {"static-tunnel", "bgp-tunnel"}

    def raw_sas() -> str:
        return Inventory.from_events(
            [{"static-tunnel": {"uniqueid": str(uid), "state": "ESTABLISHED"}} for uid in ike_ids]
            + [{"bgp-tunnel": {"uniqueid": "99", "state": "ESTABLISHED"}}]
        ).json()

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        nonlocal forwarding
        command = tuple(argv)
        calls.append(command)
        if argv[0] == DataPlaneCommandSet().systemctl:
            if argv[1:3] == ("reload-or-restart", "nebius-vpngw-agent"):
                loaded.discard("static-tunnel")
            return CommandResult(0)
        if argv[-1] == "net.ipv4.ip_forward":
            return CommandResult(0, forwarding)
        if argv[-1].startswith("net.ipv4.ip_forward="):
            forwarding = argv[-1].rsplit("=", 1)[-1]
            return CommandResult(0)
        if argv[0] == DataPlaneCommandSet().python and "nebius_vpngw.ipsec_observation" not in argv:
            return CommandResult(0)
        if "--configuration" in argv:
            return CommandResult(0, json.dumps({"connections": sorted(loaded), "shared_keys": []}))
        if argv[0] == DataPlaneCommandSet().swanctl or "nebius_vpngw.ipsec_observation" in argv:
            if "nebius_vpngw.ipsec_observation" in argv:
                return CommandResult(0, raw_sas())
            if "--terminate" in argv:
                ike_ids.remove(int(argv[argv.index("--ike-id") + 1]))
            return CommandResult(0)
        raise AssertionError(argv)

    cleaned = []

    def cleanup(action, candidate):
        assert forwarding == "0" and not ike_ids and not candidate
        cleaned.append(action.kind)
        if cleanup_failure:
            raise RuntimeError("inactive kernel cleanup incomplete")

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest="c" * 64,
        runner=runner,
        tunnel_cold_passive=True,
        static_tunnel_names=("static-tunnel",),
        inactive_static_reconciler=cleanup,
    )
    action = ControllerAction(
        ActionKind.ENTER_PASSIVE,
        "passive-op",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )

    if cleanup_failure:
        with pytest.raises(RuntimeError, match="inactive kernel cleanup incomplete"):
            runtime.enter_passive(action)
    else:
        runtime.enter_passive(action)

    assert runtime.mode() is (DataPlaneMode.BLOCKED if cleanup_failure else DataPlaneMode.PASSIVE)
    assert cleaned == [ActionKind.ENTER_PASSIVE]
    assert forwarding == "0"
    assert ike_ids == []
    assert sum("--terminate" in argv for argv in calls) == 1
    assert not any("--load-conns" in argv or "99" in argv for argv in calls)
    assert loaded == {"bgp-tunnel"}
    assert not any("--load-all" in argv for argv in calls)


@pytest.mark.parametrize("cleanup_failure", [False, True])
@pytest.mark.parametrize("protection_failure", [False, True])
def test_static_candidate_tunnel_activation_keeps_forwarding_fenced(
    tmp_path: Path,
    cleanup_failure: bool,
    protection_failure: bool,
) -> None:
    forwarding = "0"
    ike_ids: list[int] = []
    calls: list[tuple[str, ...]] = []

    def raw_sas() -> str:
        return Inventory.from_events(
            [{"static-tunnel": {"uniqueid": str(uid), "state": "ESTABLISHED"}} for uid in ike_ids]
        ).json()

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        nonlocal forwarding
        command = tuple(argv)
        calls.append(command)
        if argv[0] == DataPlaneCommandSet().systemctl:
            return CommandResult(0, "active" if "show" in argv else "")
        if argv[-1] == "net.ipv4.ip_forward":
            return CommandResult(0, forwarding)
        if argv[-1].startswith("net.ipv4.ip_forward="):
            forwarding = argv[-1].rsplit("=", 1)[-1]
            return CommandResult(0)
        if argv[0] == DataPlaneCommandSet().swanctl or "nebius_vpngw.ipsec_observation" in argv:
            if "--load-all" in argv:
                ike_ids[:] = [9]
                return CommandResult(0)
            if "nebius_vpngw.ipsec_observation" in argv:
                return CommandResult(0, raw_sas())
            return CommandResult(0)
        raise AssertionError(argv)

    protection_calls = []

    def protect():
        # A restarted cold standby has no kernel firewall table. Restore it
        # before loading tunnels or publishing routes, still under the fence.
        assert forwarding == "0" and ike_ids == []
        protection_calls.append("installed")
        if protection_failure:
            raise RuntimeError("destination protection installation failed")

    cleanup_calls = []

    def cleanup(action, candidate):
        assert forwarding == "0" and ike_ids == [9]
        cleanup_calls.append((action.kind, candidate))
        if cleanup_failure:
            raise RuntimeError("unproven inactive kernel teardown")

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest="c" * 64,
        runner=runner,
        tunnel_cold_passive=True,
        static_tunnel_names=("static-tunnel",),
        inactive_static_reconciler=cleanup,
        destination_protection=SimpleNamespace(install=protect),
    )
    passive = ControllerAction(
        ActionKind.ENTER_PASSIVE,
        "passive-op",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )
    runtime._write_state(passive, DataPlaneMode.PASSIVE)
    runtime._write_guard(passive, DataPlaneMode.PASSIVE)
    prepare = replace(
        passive,
        kind=ActionKind.PREPARE_CANDIDATE_DATAPLANE,
        operation_id="prepare-op",
    )

    if protection_failure:
        with pytest.raises(RuntimeError, match="destination protection installation failed"):
            runtime.prepare_candidate(prepare)
        assert forwarding == "0"
        assert runtime.mode() is DataPlaneMode.PASSIVE
        assert protection_calls == ["installed"]
        assert not ike_ids and not cleanup_calls
        assert not any("--load-all" in argv for argv in calls)
        return

    if cleanup_failure:
        with pytest.raises(RuntimeError, match="unproven inactive kernel teardown"):
            runtime.prepare_candidate(prepare)
    else:
        runtime.prepare_candidate(prepare)

    assert protection_calls == ["installed"]
    assert forwarding == "0"
    assert runtime.mode() is DataPlaneMode.PASSIVE
    assert ike_ids == [9]
    assert cleanup_calls == [(ActionKind.PREPARE_CANDIDATE_DATAPLANE, True)]
    assert (DataPlaneCommandSet().swanctl, "--load-all", "--noprompt") in calls


def test_local_data_plane_failed_passive_hygiene_replays_from_blocked(
    tmp_path: Path,
) -> None:
    forwarding = "1"
    materialization_attempts = 0

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        nonlocal forwarding, materialization_attempts
        if argv[0] == DataPlaneCommandSet().systemctl:
            return CommandResult(0, "active" if "show" in argv else "")
        if argv[-1] == "net.ipv4.ip_forward":
            return CommandResult(0, forwarding)
        if argv[-1].startswith("net.ipv4.ip_forward="):
            forwarding = argv[-1].rsplit("=", 1)[-1]
            return CommandResult(0)
        if argv[0] == DataPlaneCommandSet().python and "nebius_vpngw.ipsec_observation" not in argv:
            materialization_attempts += 1
            return CommandResult(1 if materialization_attempts == 1 else 0)
        if argv[0] == DataPlaneCommandSet().swanctl or "nebius_vpngw.ipsec_observation" in argv:
            return CommandResult(0)
        raise AssertionError(argv)

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest="c" * 64,
        runner=runner,
        passive_materialization_attempts=1,
        bgp_export_attempts=1,
    )
    action = ControllerAction(
        ActionKind.ENTER_PASSIVE,
        "passive-op",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )

    with pytest.raises(RuntimeError, match="materialization did not converge"):
        runtime.enter_passive(action)

    assert runtime.mode() is DataPlaneMode.BLOCKED
    assert json.loads((tmp_path / "guard.json").read_text())["data_plane_mode"] == "blocked"

    runtime.enter_passive(action)

    assert materialization_attempts == 2
    assert runtime.mode() is DataPlaneMode.PASSIVE
    assert forwarding == "0"


@pytest.mark.parametrize(
    "route_proof", ["static", "healthy", "down", "foreign", "missing", "multipath"]
)
def test_local_data_plane_observes_text_xfrm_and_exact_bgp_nexthop(tmp_path, route_proof):
    peer = "169.254.0.2"
    down_peer = "169.254.0.3"
    prefix = "10.10.0.0/24"
    policy_digest = _policy_digest({peer: (prefix,), down_peer: ()})
    route = {"dst": prefix, "dev": "xfrm0"}
    if route_proof != "static":
        route["protocol"] = "bgp"
        if route_proof != "missing":
            route["gateway"] = {
                "down": down_peer,
                "foreign": "169.254.0.4",
            }.get(route_proof, peer)
        if route_proof == "multipath":
            route["nexthops"] = [{"gateway": down_peer, "dev": "xfrm1"}]

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        if argv[0] == DataPlaneCommandSet().systemctl:
            return CommandResult(0, "active" if "show" in argv else "")
        if argv[-1] == "net.ipv4.ip_forward":
            return CommandResult(0, "0\n")
        if argv[0] == DataPlaneCommandSet().vtysh:
            command = argv[-1]
            if command == "show bgp summary json":
                return CommandResult(
                    0,
                    json.dumps(
                        {
                            "ipv4Unicast": {
                                "peers": {
                                    peer: {"state": "Established"},
                                    down_peer: {"state": "Active"},
                                }
                            }
                        }
                    ),
                )
            if command == "show bgp ipv4 unicast json":
                return CommandResult(0, json.dumps({"routes": {prefix: [{}]}}))
            if command == (f"show bgp ipv4 unicast neighbors {peer} advertised-routes json"):
                return CommandResult(
                    0,
                    json.dumps({"advertisedRoutes": {}, "totalPrefixCounter": 0}),
                )
            if command == "show running-config":
                return CommandResult(
                    0,
                    f"ip prefix-list peer-in seq 10 permit {prefix}\n"
                    f"router bgp 65000\n neighbor {peer} prefix-list peer-in in\n",
                )
        if argv[0] == DataPlaneCommandSet().ip:
            command = tuple(argv[1:])
            if command in {
                ("rule", "show"),
                ("route", "show", "169.254.0.0/16"),
            }:
                return CommandResult(0, "")
            if command == ("-j", "-4", "route", "show", "table", "all"):
                return CommandResult(
                    0,
                    json.dumps(
                        [
                            route,
                            {"dst": "fe80::/64", "dev": "xfrm0"},
                        ]
                    ),
                )
            if command == ("-j", "xfrm", "state"):
                return CommandResult(0, "src 192.0.2.10 dst 192.0.2.20\n\tif_id 0x1\n")
            if command == ("-j", "xfrm", "policy"):
                return CommandResult(0, "src 0.0.0.0/0 dst 0.0.0.0/0\n\tif_id 1\n")
            if command == ("-d", "-j", "link", "show", "type", "xfrm"):
                return CommandResult(
                    0,
                    json.dumps(
                        [
                            {
                                "ifname": "xfrm0",
                                "linkinfo": {"info_data": {"if_id": "0x1"}},
                            }
                        ]
                    ),
                )
        raise AssertionError(argv)

    observed = SystemDataPlaneRuntime(
        underlay_verifier=lambda: True,
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(peer, down_peer),
        expected_bgp_policy_digest=policy_digest,
        runner=runner,
    ).observe()

    assert observed.service_healthy
    assert observed.established_bgp_sessions == frozenset({peer})
    assert observed.learned_bgp_prefixes == frozenset({prefix})
    assert observed.usable_xfrm_prefixes == (
        frozenset({prefix}) if route_proof in {"static", "healthy"} else frozenset()
    )
    assert observed.observed_bgp_policy_digest == policy_digest
    assert observed.routing_hygiene_ready is True


@pytest.mark.parametrize(
    ("rules", "all_routes", "broad_apipa", "expected"),
    (
        (CommandResult(0, ""), CommandResult(0, "[]"), CommandResult(0, ""), True),
        (
            CommandResult(0, "220: from all lookup 220\n"),
            CommandResult(0, "[]"),
            CommandResult(0, ""),
            False,
        ),
        (
            CommandResult(0, "220: from all lookup main\n100: from all lookup 2200\n"),
            CommandResult(0, "[]"),
            CommandResult(0, ""),
            True,
        ),
        (
            CommandResult(0, ""),
            CommandResult(0, '[{"table":220,"dst":"10.10.0.0/24"}]'),
            CommandResult(0, ""),
            False,
        ),
        (
            CommandResult(0, ""),
            CommandResult(0, "[]"),
            CommandResult(0, "169.254.0.0/16 dev eth0\n"),
            False,
        ),
        (CommandResult(1, ""), CommandResult(0, "[]"), CommandResult(0, ""), False),
        (CommandResult(0, ""), CommandResult(1, ""), CommandResult(0, ""), False),
        (CommandResult(0, ""), CommandResult(0, "not-json"), CommandResult(0, ""), False),
    ),
)
def test_routing_hygiene_observation_is_exact_and_fail_closed(
    rules: CommandResult,
    all_routes: CommandResult,
    broad_apipa: CommandResult,
    expected: bool,
) -> None:
    assert _routing_hygiene_ready(rules, all_routes, broad_apipa) is expected


def test_current_frr_import_policy_digest_detects_live_drift() -> None:
    sessions = frozenset({"169.254.0.2"})
    expected = _policy_digest({"169.254.0.2": ("10.0.0.0/24",)})
    current = """
ip prefix-list ALLOW-FROM-169-254-0-2 seq 10 permit 10.0.0.0/24
router bgp 65000
 neighbor 169.254.0.2 prefix-list ALLOW-FROM-169-254-0-2 in
"""

    assert _observed_import_policy_digest(current, sessions) == expected
    assert (
        _observed_import_policy_digest(current.replace("10.0.0.0/24", "10.1.0.0/24"), sessions)
        != expected
    )


def test_active_persistence_failure_rolls_forwarding_back_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nebius_vpngw.agent.vm_ha import runtime as runtime_module

    forwarding = "0"

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        nonlocal forwarding
        if argv[-1] == "net.ipv4.ip_forward":
            return CommandResult(0, forwarding)
        if argv[-1].startswith("net.ipv4.ip_forward="):
            forwarding = argv[-1].rsplit("=", 1)[-1]
            return CommandResult(0)
        raise AssertionError(argv)

    real_write = runtime_module._atomic_write_json
    writes = 0

    def interrupted(path: Path, value: dict[str, object]) -> None:
        nonlocal writes
        writes += 1
        if writes == 2:
            raise OSError("injected durable write failure")
        real_write(path, value)

    monkeypatch.setattr(runtime_module, "_atomic_write_json", interrupted)
    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest="c" * 64,
        runner=runner,
    )
    action = ControllerAction(
        ActionKind.ENABLE_ACTIVE,
        "enable-op",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )

    with pytest.raises(OSError, match="injected"):
        runtime.enable_active(action)

    assert forwarding == "0"


def test_active_deadline_expiry_restores_forwarding_fence(tmp_path: Path) -> None:
    from nebius_vpngw.agent.local_commands import CURRENT, CommandBudget

    now = 100.0
    forwarding = "0"

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        nonlocal now, forwarding
        if argv[-1] == "net.ipv4.ip_forward":
            return CommandResult(0, forwarding)
        if argv[-1].startswith("net.ipv4.ip_forward="):
            forwarding = argv[-1].rsplit("=", 1)[-1]
            if forwarding == "1":
                now = 221.0
            return CommandResult(0)
        raise AssertionError(argv)

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest="c" * 64,
        runner=runner,
        monotonic_clock=lambda: now,
    )
    action = ControllerAction(
        ActionKind.ENABLE_ACTIVE,
        "enable-op",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )
    budget = CommandBudget(220.0)
    token = CURRENT.set(budget)
    try:
        with pytest.raises(RuntimeError):
            runtime.enable_active(action)
        assert CURRENT.get() is budget
    finally:
        CURRENT.reset(token)
    assert forwarding == "0"
    assert json.loads(runtime.guard_path.read_text())["data_plane_mode"] == "blocked"


@pytest.mark.parametrize("contended", [False, True])
def test_owner_origination_obeys_activation_lock_deadline(tmp_path, monkeypatch, contended):
    from nebius_vpngw.agent.local_commands import CURRENT, CommandBudget

    now = 100.0
    revalidations = []

    def sleep(seconds):
        nonlocal now
        now += seconds

    def flock(_fd, flags):
        assert flags & fcntl.LOCK_NB, "origination must not enter a blocking lock wait"
        raise BlockingIOError

    monkeypatch.setattr(fcntl, "flock", flock)
    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        monotonic_clock=lambda: now,
        sleeper=sleep,
        configured_bgp_sessions=(),
        expected_bgp_policy_digest="c" * 64,
    )
    action = ControllerAction(
        ActionKind.PREPARE_OWNER_ORIGINATION,
        "originate-op",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )
    token = CURRENT.set(CommandBudget(100.1 if contended else 99.0))
    try:
        with pytest.raises(TimeoutError, match="routing writer deadline expired"):
            runtime.prepare_owner_origination(action, lambda: revalidations.append(True))
    finally:
        CURRENT.reset(token)
    assert revalidations == []
    assert now <= 100.1


def test_native_repair_command_intersects_activation_deadline(tmp_path):
    from nebius_vpngw.agent.local_commands import CURRENT, CommandBudget

    timeouts = []
    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        monotonic_clock=lambda: 100.0,
        runner=lambda argv, timeout: timeouts.append(timeout) or CommandResult(0),
        configured_bgp_sessions=(),
        expected_bgp_policy_digest="c" * 64,
    )
    token = CURRENT.set(CommandBudget(101.0))
    try:
        runtime._run_before(220.0, "systemctl", "restart", "strongswan")
    finally:
        CURRENT.reset(token)
    assert timeouts == [1.0]


def test_active_preparation_failure_keeps_forwarding_fenced(tmp_path: Path) -> None:
    forwarding = "0"

    def runner(argv: tuple[str, ...], _timeout: float) -> CommandResult:
        if argv[-1] == "net.ipv4.ip_forward":
            return CommandResult(0, forwarding)
        raise AssertionError(f"forwarding changed before active preparation: {argv}")

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest="c" * 64,
        runner=runner,
        active_preparer=lambda: (_ for _ in ()).throw(RuntimeError("firewall failed")),
    )
    action = ControllerAction(
        ActionKind.ENABLE_ACTIVE,
        "enable-op",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )

    with pytest.raises(RuntimeError, match="firewall failed"):
        runtime.enable_active(action)

    assert forwarding == "0"


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_runtime_distinguishes_initial_owner_from_takeover_fencing(tmp_path: Path) -> None:
    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    ports.cloud.observe = lambda: CloudObservation(
        authoritative=True,
        allocation_id="allocation-a",
        observed_owner_node_id="node-a",
        former_owner_node_id="node-b",
        former_owner_compute_state=ComputeState.RUNNING,
        former_attachment_absent=True,
        candidate_attachment_exact=True,
        ownership_re_read_exact=True,
        ownership_epoch="7",
    )

    assert ports.routes._ownership(require_takeover_fence=False).candidate_node_id == "node-a"
    with pytest.raises(RuntimeError, match="ownership authority"):
        ports.routes._ownership(require_takeover_fence=True)
    ports.close()


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_historical_incarnation_route_reconcile_allows_running_healthy_standby(
    tmp_path: Path,
) -> None:
    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    ports.cloud.observe = lambda: CloudObservation(
        authoritative=True,
        allocation_id="allocation-a",
        observed_owner_node_id="node-a",
        former_owner_node_id="node-b",
        former_owner_compute_state=ComputeState.RUNNING,
        former_attachment_absent=True,
        candidate_attachment_exact=True,
        ownership_re_read_exact=True,
        ownership_epoch="7",
    )
    action = ControllerAction(
        ActionKind.RECONCILE_ROUTES,
        "boot-a:9:reconcile-routes:node-a",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet(
            "a" * 64,
            ports.binding.static_routes_digest,
            ports.binding.bgp_policy_digest,
        ),
        ownership_incarnation=3,
        takeover_fence_required=False,
    )

    ports.routes.reconcile(action)

    receipt = ports.routes.receipt_context()
    assert receipt is not None
    assert receipt.ownership_incarnation == 3
    ports.close()


def test_credential_bundle_rejects_noncanonical_runtime_identity(tmp_path: Path) -> None:
    config = _runtime_config(tmp_path)
    binding = VMHARuntimeBinding.model_validate(config["runtime_binding"])

    with pytest.raises(ValueError, match="non-canonical path"):
        validate_installed_credential_bundle(binding, binding.nodes[0])


def test_route_pending_intent_round_trip_binds_full_authority(tmp_path: Path) -> None:
    store = RuntimeStateStore(tmp_path / "state")
    target = VMHARouteTarget(
        project_id="project-a",
        network_id="network-a",
        workload_subnet_id="subnet-a",
        route_table_id="route-table-a",
    )
    mutation = RouteMutation(
        kind=RouteMutationKind.CREATE,
        prefix="10.0.0.0/24",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="allocation-a",
        cluster_id="cluster-a",
        route_target=target,
    )
    context = RouteReconciliationContext(
        operation_id="route-op",
        cluster_id="cluster-a",
        owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
        generation_id="a" * 64,
        configuration_digest="a" * 64,
        static_routes_digest="b" * 64,
        bgp_policy_digest="c" * 64,
        ownership_incarnation=2,
    )

    store.save_pending_mutation(mutation, context)

    assert store.load_pending_mutation() == PendingRouteMutation.for_dispatch(mutation, context)
    assert os.stat(store.pending_path).st_mode & 0o077 == 0
    payload = json.loads(store.pending_path.read_text())
    for invalid in (None, "", "0" * 64):
        payload["dispatch_scope"] = invalid
        store.pending_path.write_text(json.dumps(payload))
        with pytest.raises(ValueError, match="dispatch"):
            store.load_pending_mutation()
    del payload["dispatch_scope"]
    store.pending_path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="pending"):
        store.save_pending_mutation(mutation, context)
    assert json.loads(store.pending_path.read_text()) == payload


def test_route_pending_v1_is_read_without_rewrite(tmp_path: Path) -> None:
    store = RuntimeStateStore(tmp_path / "state")
    target = VMHARouteTarget(
        project_id="project-a",
        network_id="network-a",
        workload_subnet_id="subnet-a",
        route_table_id="route-table-a",
    )
    context = RouteReconciliationContext(
        operation_id="legacy-route-op",
        cluster_id="cluster-a",
        owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
        generation_id="a" * 64,
        configuration_digest="a" * 64,
        static_routes_digest="b" * 64,
        bgp_policy_digest="c" * 64,
        ownership_incarnation=2,
    )
    payload = {
        "context": context.to_dict(),
        "mutation": {
            "allocation_id": "allocation-a",
            "cluster_id": "cluster-a",
            "kind": "replace",
            "prefix": "10.0.0.0/24",
            "route_id": "route-old",
            "route_kind": "static",
            "route_target": target.model_dump(mode="json"),
        },
        "schema": "nebius-vpngw/vm-ha-route-mutation-intent-v1",
    }
    store.root.mkdir(mode=0o700, parents=True)
    original = (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode()
    store.pending_path.write_bytes(original)

    pending = store.load_pending_mutation()

    assert pending is not None
    assert pending.record_version == 1
    assert pending.phase is RouteMutationPhase.INTENT
    assert pending.mutation.rollback is None
    assert store.pending_path.read_bytes() == original


def test_route_pending_v2_checkpoints_accepted_operation(tmp_path: Path) -> None:
    store = RuntimeStateStore(tmp_path / "state")
    target = VMHARouteTarget(
        project_id="project-a",
        network_id="network-a",
        workload_subnet_id="subnet-a",
        route_table_id="route-table-a",
    )
    mutation = RouteMutation(
        kind=RouteMutationKind.CREATE,
        prefix="10.0.0.0/24",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="allocation-a",
        cluster_id="cluster-a",
        route_target=target,
    )
    context = RouteReconciliationContext(
        operation_id="route-op",
        cluster_id="cluster-a",
        owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
        generation_id="a" * 64,
        configuration_digest="a" * 64,
        static_routes_digest="b" * 64,
        bgp_policy_digest="c" * 64,
        ownership_incarnation=2,
    )
    accepted = AcceptedRouteOperation("action-op", "create", "cloud-op")
    store.save_pending_mutation(mutation, context)
    initial = store.load_pending_mutation()
    assert initial is not None

    successor = store.checkpoint_pending_mutation(
        initial,
        phase=RouteMutationPhase.CREATE_ACCEPTED,
        rollback=None,
        accepted_operation=accepted,
    )

    assert successor.accepted_operation == accepted
    assert store.load_pending_mutation() == successor


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_completed_route_effect_recovers_if_pending_clear_was_interrupted(tmp_path: Path) -> None:
    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    target = ports.binding.route_targets[0]
    mutation = RouteMutation(
        kind=RouteMutationKind.DELETE,
        prefix="10.0.0.0/24",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="allocation-a",
        cluster_id="cluster-a",
        route_target=target,
        route_id="old-route",
    )
    context = RouteReconciliationContext(
        operation_id="route-op",
        cluster_id="cluster-a",
        owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
        generation_id="a" * 64,
        configuration_digest="a" * 64,
        static_routes_digest=ports.binding.static_routes_digest,
        bgp_policy_digest=ports.binding.bgp_policy_digest,
        ownership_incarnation=2,
    )
    ports.routes.store.save_pending_mutation(mutation, context)
    owner = ManagedRouteOwnership("cluster-a", ManagedRouteKind.STATIC, target)
    ledger = {"old-route": owner}
    ports.routes.store.save_ledger(ledger)

    ports.routes._apply_mutation(mutation, ledger)

    assert ports.routes.store.load_pending_mutation() is None
    ports.close()


@pytest.mark.parametrize(
    (
        "mutation_kind",
        "terminal_phase",
        "successor_route_id",
        "successor_kind",
        "deleted_route_absent",
        "expected_error",
    ),
    [
        (
            RouteMutationKind.DELETE,
            RouteMutationPhase.ORIGINAL_ABSENT,
            None,
            ManagedRouteKind.STATIC,
            True,
            None,
        ),
        (
            RouteMutationKind.DELETE,
            RouteMutationPhase.ORIGINAL_ABSENT,
            None,
            ManagedRouteKind.STATIC,
            False,
            "completed route deletion changed",
        ),
        (
            RouteMutationKind.REPLACE,
            RouteMutationPhase.DESIRED_PRESENT,
            "route-new",
            ManagedRouteKind.STATIC,
            True,
            None,
        ),
        (
            RouteMutationKind.REPLACE,
            RouteMutationPhase.DESIRED_PRESENT,
            "route-new",
            ManagedRouteKind.BGP,
            True,
            "exact successor management authority",
        ),
    ],
)
@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_terminal_route_effect_recovers_after_ledger_write_before_pending_clear(
    tmp_path: Path,
    mutation_kind: RouteMutationKind,
    terminal_phase: RouteMutationPhase,
    successor_route_id: str | None,
    successor_kind: ManagedRouteKind,
    deleted_route_absent: bool,
    expected_error: str | None,
) -> None:
    state_dir = tmp_path / "state"
    first = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=state_dir,
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    target = first.binding.route_targets[0]
    rollback = (
        RouteRollbackSnapshot(
            route_id="route-old",
            resource_version="7",
            name="customer-route",
            labels=(),
            description="",
            prefix="10.0.0.0/24",
            allocation_id="old-allocation",
            route_target=target,
        )
        if mutation_kind is RouteMutationKind.REPLACE
        else None
    )
    mutation = RouteMutation(
        kind=mutation_kind,
        prefix="10.0.0.0/24",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="allocation-a",
        cluster_id="cluster-a",
        route_target=target,
        route_id="route-old",
        rollback=rollback,
    )
    context = RouteReconciliationContext(
        operation_id="route-op-before-restart",
        cluster_id="cluster-a",
        owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
        generation_id="a" * 64,
        configuration_digest="a" * 64,
        static_routes_digest=first.binding.static_routes_digest,
        bgp_policy_digest=first.binding.bgp_policy_digest,
        ownership_incarnation=2,
    )
    first.routes.store.save_pending_mutation(mutation, context)
    pending = first.routes.store.load_pending_mutation()
    assert pending is not None
    terminal = first.routes.store.checkpoint_pending_mutation(
        pending,
        phase=terminal_phase,
        rollback=rollback,
        accepted_operation=None,
    )
    owner = ManagedRouteOwnership("cluster-a", successor_kind, target)
    first.routes.store.save_ledger(
        {} if successor_route_id is None else {successor_route_id: owner}
    )
    first.close()

    class TerminalBackend(FakeRouteBackend):
        def __init__(self) -> None:
            super().__init__()
            self.applied: list[RouteMutation] = []

        def apply_mutation(self, candidate: RouteMutation) -> str | None:
            self.applied.append(candidate)
            return successor_route_id

        def recover_deleted_route(self, candidate: RouteMutation) -> bool:
            assert candidate == mutation
            return deleted_route_absent

    backend = TerminalBackend()
    restarted = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=state_dir,
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: backend,
        data_plane_factory=FakeDataPlane,
    )
    assert restarted.routes.store.load_pending_mutation() == terminal
    ledger = restarted.routes.store.load_ledger()

    if expected_error is not None:
        with pytest.raises(RuntimeError, match=expected_error):
            restarted.routes._apply_mutation(mutation, ledger)
        if mutation_kind is RouteMutationKind.DELETE:
            assert backend.applied == []
        assert restarted.routes.store.load_pending_mutation() == terminal
        assert restarted.routes.store.load_ledger() == (
            {} if successor_route_id is None else {successor_route_id: owner}
        )
        restarted.close()
        return

    restarted.routes._apply_mutation(mutation, ledger)

    assert backend.applied == ([mutation] if mutation_kind is RouteMutationKind.REPLACE else [])
    assert restarted.routes.store.load_pending_mutation() is None
    assert restarted.routes.store.load_ledger() == (
        {} if successor_route_id is None else {successor_route_id: owner}
    )
    restarted.close()


@pytest.mark.parametrize(
    ("mutation_kind", "route_id"),
    [
        (RouteMutationKind.CREATE, None),
        (RouteMutationKind.DELETE, "old-route"),
        (RouteMutationKind.REPLACE, "old-route"),
    ],
)
@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_pending_route_mutation_recovers_across_new_controller_operation(
    tmp_path: Path,
    mutation_kind: RouteMutationKind,
    route_id: str | None,
) -> None:
    backend = FakeRouteBackend()
    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: backend,
        data_plane_factory=FakeDataPlane,
    )
    ports.cloud.observe = lambda: CloudObservation(
        authoritative=True,
        allocation_id="allocation-a",
        observed_owner_node_id="node-a",
        former_owner_node_id="node-b",
        former_owner_compute_state=ComputeState.STOPPED,
        former_attachment_absent=True,
        candidate_attachment_exact=True,
        ownership_re_read_exact=True,
        ownership_epoch="7",
    )
    target = ports.binding.route_targets[0]
    mutation = RouteMutation(
        kind=mutation_kind,
        prefix="10.0.0.0/24",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="allocation-a",
        cluster_id="cluster-a",
        route_target=target,
        route_id=route_id,
        rollback=(
            RouteRollbackSnapshot(
                route_id="old-route",
                resource_version="7",
                name="customer-route",
                labels=(),
                description="",
                prefix="10.0.0.0/24",
                allocation_id="old-allocation",
                route_target=target,
            )
            if mutation_kind is RouteMutationKind.REPLACE
            else None
        ),
    )
    old_context = RouteReconciliationContext(
        operation_id="route-op-before-reboot",
        cluster_id="cluster-a",
        owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
        generation_id="a" * 64,
        configuration_digest="a" * 64,
        static_routes_digest=ports.binding.static_routes_digest,
        bgp_policy_digest=ports.binding.bgp_policy_digest,
        ownership_incarnation=2,
    )
    if route_id is not None:
        ports.routes.store.save_ledger(
            {
                route_id: ManagedRouteOwnership(
                    "cluster-a",
                    ManagedRouteKind.STATIC,
                    target,
                )
            }
        )
    ports.routes.store.save_pending_mutation(mutation, old_context)
    action = ControllerAction(
        ActionKind.RECONCILE_ROUTES,
        "route-op-after-reboot",
        "boot-after-reboot",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet(
            "a" * 64,
            ports.binding.static_routes_digest,
            ports.binding.bgp_policy_digest,
        ),
        ownership_incarnation=2,
    )

    ports.routes.reconcile(action)

    assert ports.routes.store.load_pending_mutation() is None
    receipt = ports.routes.store.load_route_reconciliation_receipt()
    assert receipt is not None
    assert receipt["context"]["operation_id"] == "route-op-after-reboot"
    assert backend.reconciliation_operation_ids == [
        "route-op-after-reboot",
        "route-op-before-reboot",
        "route-op-after-reboot",
    ]
    ports.close()


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_pending_route_mutation_rejects_changed_reboot_authority(tmp_path: Path) -> None:
    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    ports.cloud.observe = lambda: CloudObservation(
        authoritative=True,
        allocation_id="allocation-a",
        observed_owner_node_id="node-a",
        former_owner_node_id="node-b",
        former_owner_compute_state=ComputeState.STOPPED,
        former_attachment_absent=True,
        candidate_attachment_exact=True,
        ownership_re_read_exact=True,
        ownership_epoch="7",
    )
    mutation = RouteMutation(
        kind=RouteMutationKind.DELETE,
        prefix="10.0.0.0/24",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="allocation-a",
        cluster_id="cluster-a",
        route_target=ports.binding.route_targets[0],
        route_id="old-route",
    )
    ports.routes.store.save_pending_mutation(
        mutation,
        RouteReconciliationContext(
            operation_id="route-op-before-reboot",
            cluster_id="cluster-a",
            owner_node_id="node-a",
            allocation_id="allocation-a",
            ownership_epoch="7",
            generation_id="b" * 64,
            configuration_digest="a" * 64,
            static_routes_digest=ports.binding.static_routes_digest,
            bgp_policy_digest=ports.binding.bgp_policy_digest,
            ownership_incarnation=2,
        ),
    )
    action = ControllerAction(
        ActionKind.RECONCILE_ROUTES,
        "route-op-after-reboot",
        "boot-after-reboot",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet(
            "a" * 64,
            ports.binding.static_routes_digest,
            ports.binding.bgp_policy_digest,
        ),
        ownership_incarnation=2,
    )

    with pytest.raises(RuntimeError, match="does not match the current controller authority"):
        ports.routes.reconcile(action)

    assert ports.routes.store.load_pending_mutation() is not None
    ports.close()


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_compensated_route_replacement_requires_a_new_controller_operation(
    tmp_path: Path,
) -> None:
    backend = FakeRouteBackend()
    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: backend,
        data_plane_factory=FakeDataPlane,
    )
    ports.cloud.observe = lambda: CloudObservation(
        authoritative=True,
        allocation_id="allocation-a",
        observed_owner_node_id="node-a",
        former_owner_node_id="node-b",
        former_owner_compute_state=ComputeState.STOPPED,
        former_attachment_absent=True,
        candidate_attachment_exact=True,
        ownership_re_read_exact=True,
        ownership_epoch="7",
    )
    target = ports.binding.route_targets[0]
    rollback = RouteRollbackSnapshot(
        route_id="route-old",
        resource_version="7",
        name="customer-route",
        labels=(),
        description="",
        prefix="10.0.0.0/24",
        allocation_id="old-allocation",
        route_target=target,
    )
    mutation = RouteMutation(
        kind=RouteMutationKind.REPLACE,
        prefix="10.0.0.0/24",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="allocation-a",
        cluster_id="cluster-a",
        route_target=target,
        route_id="route-old",
        rollback=rollback,
    )
    context = RouteReconciliationContext(
        operation_id="route-op-before-reboot",
        cluster_id="cluster-a",
        owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
        generation_id="a" * 64,
        configuration_digest="a" * 64,
        static_routes_digest=ports.binding.static_routes_digest,
        bgp_policy_digest=ports.binding.bgp_policy_digest,
        ownership_incarnation=2,
    )
    ports.routes.store.save_pending_mutation(mutation, context)
    owner = ManagedRouteOwnership("cluster-a", ManagedRouteKind.STATIC, target)
    ports.routes.store.save_ledger({"route-old": owner})
    initial = ports.routes.store.load_pending_mutation()
    assert initial is not None
    compensated = ports.routes.store.checkpoint_pending_mutation(
        initial,
        phase=RouteMutationPhase.RESTORED,
        rollback=rollback,
        accepted_operation=None,
    )
    action = ControllerAction(
        ActionKind.RECONCILE_ROUTES,
        context.operation_id,
        "boot-before-reboot",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet(
            "a" * 64,
            ports.binding.static_routes_digest,
            ports.binding.bgp_policy_digest,
        ),
        ownership_incarnation=2,
    )

    with pytest.raises(RuntimeError, match="terminally compensated"):
        ports.routes.reconcile(action)

    assert ports.routes.store.load_pending_mutation() == compensated

    ports.routes.reconcile(replace(action, operation_id="route-op-after-reboot"))

    assert ports.routes.store.load_pending_mutation() is None
    assert ports.routes.store.load_ledger() == {"route-restored": owner}
    assert backend.reconciliation_operation_ids == [
        "route-op-before-reboot",
        "route-op-before-reboot",
        "route-op-after-reboot",
        "route-op-before-reboot",
        "route-op-after-reboot",
    ]
    ports.close()


@pytest.mark.parametrize(
    "mismatch", ["missing-labels", "allocation", "managed", "cluster", "target", "kind"]
)
@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_replacement_recovery_rejects_a_different_ledger_kind(
    tmp_path: Path, mismatch: str
) -> None:
    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    target = ports.binding.route_targets[0]
    labels = NebiusSDKRouteBackend._authority_labels(
        cluster_id="cluster-a",
        allocation_id="allocation-a",
        route_target=target,
        route_kind=ManagedRouteKind.BGP,
    )
    if mismatch == "missing-labels":
        labels = {}
    elif mismatch != "allocation":
        key = {
            "managed": NebiusSDKRouteBackend._AUTHORITY_MANAGED_LABEL,
            "cluster": NebiusSDKRouteBackend._AUTHORITY_CLUSTER_LABEL,
            "target": NebiusSDKRouteBackend._AUTHORITY_TARGET_LABEL,
            "kind": NebiusSDKRouteBackend._AUTHORITY_KIND_LABEL,
        }[mismatch]
        labels[key] = "foreign"
    rollback = RouteRollbackSnapshot(
        route_id="route-old",
        resource_version="7",
        name="customer-route",
        labels=tuple(sorted(labels.items())),
        description="",
        prefix="10.0.0.0/24",
        allocation_id="old-allocation" if mismatch == "allocation" else "allocation-a",
        route_target=target,
    )
    mutation = RouteMutation(
        kind=RouteMutationKind.REPLACE,
        prefix="10.0.0.0/24",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="allocation-a",
        cluster_id="cluster-a",
        route_target=target,
        route_id="route-old",
        rollback=rollback,
    )
    context = RouteReconciliationContext(
        operation_id="route-op",
        cluster_id="cluster-a",
        owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
        generation_id="a" * 64,
        configuration_digest="a" * 64,
        static_routes_digest=ports.binding.static_routes_digest,
        bgp_policy_digest=ports.binding.bgp_policy_digest,
        ownership_incarnation=2,
    )
    ports.routes.store.save_pending_mutation(mutation, context)
    ledger = {
        "route-old": ManagedRouteOwnership(
            "cluster-a",
            ManagedRouteKind.BGP,
            target,
        )
    }
    ports.routes.store.save_ledger(ledger)

    with pytest.raises(RuntimeError, match="exact durable management authority"):
        ports.routes._apply_mutation(mutation, ledger)

    assert ports.routes.store.load_pending_mutation() is not None
    ports.close()


@pytest.mark.parametrize("mode", ["static", "bgp", "bgp-ineligible", "unbound"])
@pytest.mark.parametrize("pending", [False, True])
@pytest.mark.parametrize("path_case", ["healthy", "path-down", "forwarding-off"])
@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_sampler_distinguishes_serving_failure_and_pending_recovery(
    tmp_path, monkeypatch, mode, pending, path_case
):
    from tests.unit.test_ha_tunnel_selection import config as tunnel_config
    from tests.unit.test_vm_ha_controller import _cloud, _peer, _snapshot

    from nebius_vpngw.agent.vm_ha.evidence import PeerEvidenceTracker
    from nebius_vpngw.agent.vm_ha.heartbeat import HeartbeatPublisher
    from nebius_vpngw.agent.vm_ha_controller import ControllerCheckpoint, HAState, VMHAController

    forwarding = path_case != "forwarding-off"
    path_ready = path_case != "path-down"
    from nebius_vpngw.agent.vm_ha.runtime import BoundRouteRuntime
    from nebius_vpngw.agent.vm_ha.tunnels import STATE_NAME

    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        mtls_snapshot_provider=_fake_mtls_snapshot,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    state_dir = tmp_path / "sample"
    state_dir.mkdir()
    state_path = state_dir / "data-plane.json"
    state_path.write_text('{"mode":"active"}')
    config_path = tmp_path / "sample.yaml"
    import yaml

    sample_config = tunnel_config("bgp" if mode == "bgp-ineligible" else mode)
    if mode == "unbound":
        sample_config = {"connections": [], "vm_ha": {}}
    elif mode == "bgp-ineligible":
        sample_config["connections"][0]["tunnels"].pop()
    config_path.write_text(yaml.safe_dump(sample_config))
    ports = replace(
        ports,
        data_plane=SystemDataPlaneRuntime(
            state_path=state_path,
            guard_path=state_dir / "guard.json",
            configured_bgp_sessions=(),
            expected_bgp_policy_digest="a" * 64,
        ),
    )
    monkeypatch.setattr(
        SystemDataPlaneRuntime,
        "observe",
        lambda self, **kwargs: SimpleNamespace(forwarding_enabled=forwarding),
    )
    monkeypatch.setattr(
        BoundRouteRuntime,
        "readiness",
        lambda self, strict=False: LocalReadiness(
            True, path_ready, True, True, protection_ready=True
        ),
    )
    # This test isolates publication/receiver semantics with synthetic readiness.
    # Real native exports and bound selector context are exercised below.
    monkeypatch.setattr(
        "nebius_vpngw.agent.vm_ha.tunnel_runtime._selection_context",
        lambda cfg, state_dir: None,
    )
    ports.cloud.observe = lambda: pytest.fail("sampler cannot read cloud")
    if pending:
        (state_dir / STATE_NAME).write_text("{}")
        monkeypatch.setattr(
            "nebius_vpngw.agent.vm_ha.tunnels.read_state",
            lambda path: {"operation": {"phase": "verify", "connection": "site"}},
        )
    before = {p.name: p.read_bytes() for p in state_dir.iterdir()}
    ready = ports.sample_local_health(
        config_path=config_path, state_dir=state_dir, deadline=105, clock=lambda: 100
    )
    complete = not pending or mode == "bgp"
    protects = forwarding and path_ready and complete
    assert ready.serving_ready is protects
    assert ready.sample_complete is complete
    assert ready.service_healthy is forwarding

    # Carry the actual sampler result through publication and causal reception to
    # the peer's ordinary failure decision. Pending BGP intent grants no grace.
    now, received = [100.0], []
    proof = PeerEvidenceTracker(
        local_node_id="node-b",
        peer_node_id="node-a",
        generation_id=_peer().generation_id,
        clock=lambda: now[0],
    )
    publisher = HeartbeatPublisher(
        sample=lambda deadline: ready,
        identity=lambda: "unchanged-observed-path",
        service_identity=lambda: "same-boot-and-config",
        build=lambda snapshot, local, evidence: replace(
            _peer(),
            service_healthy=bool(local and local.service_healthy),
            route_ready=bool(local and local.transfer_ready),
            promotion_ready=False,
            authority_ready=forwarding,
            evidence=replace(
                evidence, echo=proof.issue(_peer(node_id="node-b")).evidence.challenge
            ),
        ),
        send=lambda heartbeat, remaining: received.append(proof.accept(heartbeat)),
        clock=lambda: now[0],
    )
    publisher.observed(None)
    controller = VMHAController(peer_timeout_seconds=10, suspicion_seconds=5)
    checkpoint = ControllerCheckpoint(state=HAState.NORMAL)
    cloud = replace(_cloud(), former_attachment_exact=True, candidate_attachment_absent=True)
    for elapsed in (0, 6):
        now[0] = 100.0 + elapsed
        publisher.collect()
        publisher.publish()
        result = controller.decide(
            _snapshot(
                now=now[0], cloud=cloud, peer_heartbeat=received[-1], peer_received_at=now[0]
            ),
            checkpoint,
        )
        checkpoint = result.checkpoint
    assert (result.action is not None and result.action.kind is ActionKind.STOP_FORMER_OWNER) is (
        not forwarding
    )
    assert {p.name: p.read_bytes() for p in state_dir.iterdir()} == before
    ports.close()


@pytest.mark.parametrize("case", ["healthy", "unknown-bgp", "missing-rib", "missing-xfrm"])
@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_pending_bgp_sampler_requires_complete_native_evidence(tmp_path, case, monkeypatch):
    import yaml
    from tests.unit.test_ha_tunnel_selection import AUTH, Effects, config

    from nebius_vpngw.agent.vm_ha.tunnels import STATE_NAME, TunnelController

    # This fixture supplies complete SA/FRR evidence; loader admission is covered
    # separately with real canonical files and malformed connection inventories.
    monkeypatch.setattr(
        "nebius_vpngw.agent.vm_ha.tunnel_runtime.authorized_configuration",
        lambda cfg: ConfigurationInventory(),
    )

    cfg = config("bgp")
    peers = tuple(t["inner_remote_ip"] for t in cfg["connections"][0]["tunnels"])
    prefix = cfg["connections"][0]["remote_prefixes"][0]
    digest = _policy_digest({peer: (prefix,) for peer in peers})
    calls = []

    def runner(argv, timeout):
        command = Path(argv[0]).name
        calls.append((tuple(argv), timeout))
        if command == "systemctl":
            return CommandResult(0, "active\n")
        if command == "sysctl":
            return CommandResult(0, "1\n")
        if command == "vtysh":
            if argv[-1] == "show bgp summary json":
                states = {peer: {"state": "Established"} for peer in peers}
                if case == "unknown-bgp":
                    states[peers[1]] = {"state": "Unavailable"}
                return CommandResult(0, json.dumps({"ipv4Unicast": {"peers": states}}))
            if argv[-1] == "show bgp ipv4 unicast json":
                return CommandResult(
                    0, json.dumps({"routes": {} if case == "missing-rib" else {prefix: [{}]}})
                )
            if argv[-1].endswith("advertised-routes json"):
                return CommandResult(0, '{"advertisedRoutes": {}, "totalPrefixCounter": 0}')
            if argv[-1] == "show running-config":
                return CommandResult(
                    0,
                    f"ip prefix-list peer-in seq 10 permit {prefix}\nrouter bgp 65000\n"
                    + "".join(f" neighbor {peer} prefix-list peer-in in\n" for peer in peers),
                )
        if command == "ip":
            args = tuple(argv[1:])
            if args in {("rule", "show"), ("route", "show", "169.254.0.0/16")}:
                return CommandResult(0, "")
            if args == ("-j", "-4", "route", "show", "table", "all"):
                return CommandResult(
                    0,
                    json.dumps(
                        [{"dst": prefix, "dev": "xfrm0", "protocol": "bgp", "gateway": peers[0]}]
                    ),
                )
            if args in {("-j", "xfrm", "state"), ("-j", "xfrm", "policy")}:
                return CommandResult(
                    0,
                    ""
                    if case == "missing-xfrm"
                    else "src 192.0.2.10 dst 192.0.2.20\n\tif_id 100\n",
                )
            if args == ("-d", "-j", "link", "show", "type", "xfrm"):
                return CommandResult(
                    0, '[{"ifname":"xfrm0","linkinfo":{"info_data":{"if_id":100}}}]'
                )
        raise AssertionError(argv)

    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "binding",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        mtls_snapshot_provider=_fake_mtls_snapshot,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    state_dir = tmp_path / "sample"
    state_dir.mkdir()
    config_path = tmp_path / "sample.yaml"
    config_path.write_text(yaml.safe_dump(cfg))
    state_path = state_dir / "data-plane.json"
    state_path.write_text('{"schema":"nebius-vpngw/vm-ha-data-plane-v1","mode":"active"}')
    selector = TunnelController(cfg, state_dir / STATE_NAME, Effects())
    selector.tick(AUTH, 100)
    selector.request("failover", "backup", AUTH, 101)
    ports = replace(
        ports,
        data_plane=SystemDataPlaneRuntime(
            underlay_verifier=lambda: True,
            state_path=state_path,
            guard_path=state_dir / "guard.json",
            configured_bgp_sessions=peers,
            expected_bgp_policy_digest=digest,
            runner=runner,
        ),
    )
    ports.routes.bgp_policies = [{"remote_prefixes": [prefix]}]
    ports.routes.expected_import_policy_digest = digest
    ports.cloud.observe = lambda: pytest.fail("native sampler cannot observe cloud")
    before = {p.name: p.read_bytes() for p in state_dir.iterdir()}
    ready = ports.sample_local_health(
        config_path=config_path, state_dir=state_dir, deadline=105, clock=lambda: 102
    )
    assert ready.sample_complete
    assert ready.serving_ready is (case == "healthy")
    assert ready.promotion_ready is (case == "healthy")
    assert calls and all(0 < timeout <= 3 for _, timeout in calls)
    assert {p.name: p.read_bytes() for p in state_dir.iterdir()} == before
    ports.close()


@pytest.mark.parametrize(
    "case",
    [
        "normal-policy",
        "previous-override",
        "release-requested-policy",
        "release-missing-rib",
        "release-extra-export",
        "unknown-bgp",
        "missing-rib",
        "missing-xfrm",
        "missing-export",
        "extra-export",
        "completed",
        "passive",
        "stale-authority",
    ],
)
@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_pending_bgp_health_accepts_only_complete_serving_transition_policy(
    tmp_path, case, monkeypatch
):
    import yaml
    from tests.unit.test_ha_tunnel_selection import AUTH, Effects, config

    from nebius_vpngw.agent.vm_ha.tunnels import STATE_NAME, TunnelController
    from nebius_vpngw.agent.vm_ha_checkpoint import controller_checkpoint_to_dict
    from nebius_vpngw.agent.vm_ha_controller import ControllerCheckpoint

    monkeypatch.setattr(
        "nebius_vpngw.agent.vm_ha.tunnel_runtime.authorized_configuration",
        lambda cfg: ConfigurationInventory(),
    )

    cfg = config("bgp")
    cfg["gateway"]["local_prefixes"] = ["10.0.0.0/24"]
    cfg["vm_ha"].update(
        node={"node_id": AUTH.owner},
        runtime_binding={"shared_allocation_id": AUTH.allocation},
        generation={"generation_id": AUTH.generation},
    )
    peers = tuple(t["inner_remote_ip"] for t in cfg["connections"][0]["tunnels"])
    prefix = cfg["connections"][0]["remote_prefixes"][0]
    digest = _policy_digest({peer: (prefix,) for peer in peers})
    calls = []

    def runner(argv, timeout):
        command = Path(argv[0]).name
        calls.append((tuple(argv), timeout))
        if command == "systemctl":
            return CommandResult(0, "active\n")
        if command == "sysctl":
            return CommandResult(0, "0\n" if case == "passive" else "1\n")
        if command == "vtysh":
            if argv[-1] == "show bgp summary json":
                states = {peer: {"state": "Established"} for peer in peers}
                if case == "unknown-bgp":
                    states[peers[1]] = {"state": "Unavailable"}
                return CommandResult(0, json.dumps({"ipv4Unicast": {"peers": states}}))
            if argv[-1] == "show bgp ipv4 unicast json":
                return CommandResult(
                    0,
                    json.dumps(
                        {
                            "routes": {}
                            if case in {"missing-rib", "release-missing-rib"}
                            else {prefix: [{}]}
                        }
                    ),
                )
            if argv[-1].endswith("advertised-routes json"):
                # Native FRR still serves the predecessor while cloud authority
                # revalidation delays application of the durable new selection.
                prefixes = {"10.0.0.0/24"}
                if (
                    case in {"previous-override", "stale-authority"}
                    and peers[1] in argv[-1]
                    or case.startswith("release-")
                    and peers[0] in argv[-1]
                    or case == "missing-export"
                ):
                    prefixes = set()
                elif case in {"extra-export", "release-extra-export"}:
                    prefixes.add("10.99.0.0/24")
                return CommandResult(
                    0,
                    json.dumps(
                        {
                            "advertisedRoutes": {p: {} for p in prefixes},
                            "totalPrefixCounter": len(prefixes),
                        }
                    ),
                )
            if argv[-1] == "show running-config":
                return CommandResult(
                    0,
                    f"ip prefix-list peer-in seq 10 permit {prefix}\nrouter bgp 65000\n"
                    + "".join(f" neighbor {peer} prefix-list peer-in in\n" for peer in peers),
                )
        if command == "ip":
            args = tuple(argv[1:])
            if args in {("rule", "show"), ("route", "show", "169.254.0.0/16")}:
                return CommandResult(0, "")
            if args == ("-j", "-4", "route", "show", "table", "all"):
                return CommandResult(
                    0,
                    json.dumps(
                        [{"dst": prefix, "dev": "xfrm0", "protocol": "bgp", "gateway": peers[0]}]
                    ),
                )
            if args in {("-j", "xfrm", "state"), ("-j", "xfrm", "policy")}:
                return CommandResult(
                    0,
                    ""
                    if case == "missing-xfrm"
                    else "src 192.0.2.10 dst 192.0.2.20\n\tif_id 100\n",
                )
            if args == ("-d", "-j", "link", "show", "type", "xfrm"):
                return CommandResult(
                    0, '[{"ifname":"xfrm0","linkinfo":{"info_data":{"if_id":100}}}]'
                )
        raise AssertionError(argv)

    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "binding",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        mtls_snapshot_provider=_fake_mtls_snapshot,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    state_dir = tmp_path / "sample"
    state_dir.mkdir()
    config_path = tmp_path / "sample.yaml"
    config_path.write_text(yaml.safe_dump(cfg))
    state_path = state_dir / "data-plane.json"
    state_path.write_text('{"schema":"nebius-vpngw/vm-ha-data-plane-v1","mode":"active"}')
    selector = TunnelController(cfg, state_dir / STATE_NAME, Effects())
    selector.tick(AUTH, 100)
    selector.request("failover", "backup", AUTH, 101)
    selector.tick(AUTH, 102)  # Publishes new intent; fake effects leave native policy unchanged.
    assert selector.state["selected"] == {"site": "backup"}
    if case.startswith("release-"):
        # Exercise the real timeout transition; the observer below represents
        # FRR still serving the installed target during restoration revalidation.
        selector.tick(AUTH, selector.state["operation"]["deadline"] + 1)
        assert selector.state["operation"]["verb"] == "release"
        assert selector.state["selected"] == {}
    if case == "completed":
        selector.state["operation"]["phase"] = "succeeded"
        selector._save()
    if case == "passive":
        state_path.write_text('{"schema":"nebius-vpngw/vm-ha-data-plane-v1","mode":"passive"}')
    (state_dir / "controller-checkpoint.json").write_text(
        json.dumps(
            controller_checkpoint_to_dict(
                ControllerCheckpoint(ownership_incarnation=2 if case == "stale-authority" else 1)
            )
        )
    )
    ports = replace(
        ports,
        data_plane=SystemDataPlaneRuntime(
            underlay_verifier=lambda: True,
            state_path=state_path,
            guard_path=state_dir / "guard.json",
            configured_bgp_sessions=peers,
            expected_bgp_policy_digest=digest,
            runner=runner,
        ),
    )
    ports.routes.bgp_policies = [{"remote_prefixes": [prefix]}]
    ports.routes.expected_import_policy_digest = digest
    ports.cloud.observe = lambda: pytest.fail("native sampler cannot observe cloud")
    before = {p.name: p.read_bytes() for p in state_dir.iterdir()}
    ready = ports.sample_local_health(
        config_path=config_path, state_dir=state_dir, deadline=105, clock=lambda: 102
    )
    # Passive import policy cannot be authenticated from this active-policy
    # fixture. Treat that evidence as unknown before owner origination.
    assert ready.sample_complete is (case != "passive")
    healthy = case in {"normal-policy", "previous-override", "release-requested-policy"}
    assert ready.serving_ready is healthy
    assert ready.promotion_ready is healthy
    assert calls and all(0 < timeout <= 3 for _, timeout in calls)
    assert {p.name: p.read_bytes() for p in state_dir.iterdir()} == before
    ports.close()


def configuration_payload(value):
    if value == "[]":
        return ConfigurationInventory().json()
    if value == '["edge"]':
        return ConfigurationInventory(frozenset({"edge"}), frozenset({"ike-psk-1"})).json()
    if value == "missing-key":
        return ConfigurationInventory(frozenset({"edge"})).json()
    return value


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_pending_repair_verification_port_fences_before_lock_or_cloud(tmp_path: Path) -> None:
    from nebius_vpngw.agent.local_commands import CURRENT, CommandBudget
    from nebius_vpngw.agent.vm_ha_controller import RepairAttempt

    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        mtls_snapshot_provider=_fake_mtls_snapshot,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    calls = []

    def run(argv, timeout):
        calls.append((tuple(argv), timeout))
        return CommandResult(0, "0" if "-n" in argv else "")

    plane = SystemDataPlaneRuntime(
        state_path=tmp_path / "data-plane.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest="c" * 64,
        runner=run,
        monotonic_clock=lambda: 104,
    )
    ports = replace(ports, data_plane=plane)
    ports.cloud.observe = lambda: pytest.fail("emergency fencing must not await cloud authority")
    repair = RepairAttempt(
        operation_id="boot-a:1:repair-local-dataplane:node-a",
        owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
        ownership_incarnation=0,
        generation_id="a" * 64,
        boot_id="boot-a",
        failure_fingerprint=("daemon-failed:frr",),
        started_at=100,
        deadline_at=105,
    )
    descriptor = os.open(tmp_path / "routing.lock", os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    token = CURRENT.set(CommandBudget(103))
    try:
        ports.fence_repair_verification(repair)
    finally:
        CURRENT.reset(token)
        os.close(descriptor)
        ports.close()
    assert calls == [
        ((DataPlaneCommandSet().sysctl, "-w", "net.ipv4.ip_forward=0"), 0.75),
        ((DataPlaneCommandSet().sysctl, "-n", "net.ipv4.ip_forward"), 0.2),
    ]
    guard = json.loads((tmp_path / "guard.json").read_text())
    assert guard["data_plane_mode"] == "blocked" and guard["guard_boot_id"] == "boot-a"
    assert guard["generation_id"] == ports.binding.generation_id


@pytest.mark.parametrize(
    "loaded,sas,complete,expected",
    [
        (["bgp"], ["bgp"], True, True),
        (["bgp", "static"], ["bgp"], True, False),
        (["bgp"], ["bgp", "static"], True, False),
        ([], [], False, None),
    ],
)
def test_static_cold_inventory_distinguishes_responders_sessions_and_unknown(
    tmp_path, loaded, sas, complete, expected
):
    def runner(argv, timeout):
        assert "--configuration" in argv
        return CommandResult(
            0, json.dumps({"connections": loaded, "shared_keys": []}) if complete else "{}"
        )

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "state.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest="c" * 64,
        runner=runner,
        tunnel_cold_passive=True,
        static_tunnel_names=("static",),
    )
    raw = Inventory.from_events(
        [{name: {"uniqueid": str(i + 1), "state": "ESTABLISHED"}} for i, name in enumerate(sas)]
    ).json()
    assert runtime._static_suspension(raw) is expected


@pytest.mark.parametrize("static_state", [None, "CONNECTING", "ESTABLISHED"])
def test_candidate_wait_never_accepts_only_bgp_or_negotiating_static(tmp_path, static_state):
    from dataclasses import replace

    calls = []
    sas = [{"bgp": {"uniqueid": "42", "state": "ESTABLISHED"}}]
    if static_state:
        sas.append({"static": {"uniqueid": "7", "state": static_state}})

    def runner(argv, timeout):
        calls.append(argv)
        if "nebius_vpngw.ipsec_observation" in argv:
            return CommandResult(0, Inventory.from_events(sas).json())
        if argv[-1] == "net.ipv4.ip_forward":
            return CommandResult(0, "0")
        return CommandResult(0)

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "state.json",
        guard_path=tmp_path / "guard.json",
        routing_lock_path=tmp_path / "routing.lock",
        configured_bgp_sessions=(),
        expected_bgp_policy_digest="c" * 64,
        runner=runner,
        tunnel_cold_passive=True,
        static_tunnel_names=("static",),
        passive_materialization_attempts=2,
        passive_materialization_interval=0,
    )
    action = ControllerAction(
        ActionKind.ENTER_PASSIVE,
        "passive",
        "boot-a",
        "node-a",
        "allocation-a",
        "9",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )
    runtime._write_state(action, DataPlaneMode.PASSIVE)
    runtime._write_guard(action, DataPlaneMode.PASSIVE)
    action = replace(action, kind=ActionKind.PREPARE_CANDIDATE_DATAPLANE, operation_id="prepare")
    if static_state == "ESTABLISHED":
        runtime.prepare_candidate(action)
    else:
        with pytest.raises(RuntimeError, match="IKE SA establishment"):
            runtime.prepare_candidate(action)
    assert not any("net.ipv4.ip_forward=1" in argv for argv in calls)


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_static_names_use_canonical_inheritance_and_disabled_tunnel_projection(tmp_path):
    config = _runtime_config(tmp_path)
    config["defaults"] = {"routing": {"mode": "static"}}
    config["connections"] = [
        {
            "name": "site",
            "tunnels": [
                {"name": "inherited", "remote_public_ip": "192.0.2.10"},
                {"name": "disabled", "remote_public_ip": "192.0.2.11", "ha_role": "disable"},
                {"name": "bgp-override", "remote_public_ip": "192.0.2.12", "routing_mode": "bgp"},
            ],
        }
    ]
    captured = {}

    def factory(**kwargs):
        captured.update(kwargs)
        return FakeDataPlane(**kwargs)

    ports = build_runtime_ports(
        config,
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=factory,
    )
    assert captured["static_tunnel_names"] == ("inherited",)
    ports.close()


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_local_sampler_does_not_wait_for_blocked_controller_diagnostics(tmp_path, monkeypatch):
    import threading
    import time

    import yaml
    from tests.unit.test_ha_tunnel_selection import config as tunnel_config

    from nebius_vpngw.agent.vm_ha import diagnostics
    from nebius_vpngw.agent.vm_ha.runtime import BoundRouteRuntime

    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        mtls_snapshot_provider=_fake_mtls_snapshot,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    state_dir = tmp_path / "sample"
    state_dir.mkdir()
    state_path = state_dir / "data-plane.json"
    state_path.write_text('{"mode":"active"}')
    config_path = tmp_path / "sample.yaml"
    config_path.write_text(yaml.safe_dump(tunnel_config("bgp")))
    ports = replace(
        ports,
        data_plane=SystemDataPlaneRuntime(
            state_path=state_path,
            guard_path=state_dir / "guard.json",
            configured_bgp_sessions=(),
            expected_bgp_policy_digest="a" * 64,
        ),
    )

    def observe(self, **kw):
        assert _routing_hygiene_ready(
            CommandResult(0, ""), CommandResult(0, "[]"), CommandResult(0, "")
        )
        for scope in ("underlay", "protection"):
            diagnostics.diagnostic("routing-safety-observation", scope=scope, reason="ready")
        return SimpleNamespace(forwarding_enabled=True)

    monkeypatch.setattr(SystemDataPlaneRuntime, "observe", observe)
    monkeypatch.setattr(
        BoundRouteRuntime,
        "readiness",
        lambda self, strict=False: LocalReadiness(True, True, True, True, protection_ready=True),
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.vm_ha.tunnel_runtime._selection_context", lambda *a: None
    )
    entered, release = threading.Event(), threading.Event()

    def blocked_sink():
        with diagnostics._LOCK:
            entered.set()
            release.wait(2)

    thread = threading.Thread(target=blocked_sink)
    thread.start()
    assert entered.wait(1)
    try:
        began = time.monotonic()
        ready = ports.sample_local_health(
            config_path=config_path, state_dir=state_dir, deadline=105, clock=lambda: 100
        )
        assert ready.serving_ready
        assert time.monotonic() - began < 1
    finally:
        release.set()
        thread.join(3)
        ports.close()
    assert not thread.is_alive()
    # Suppression is scoped to collection, never inherited by the controller.
    writes = []
    monkeypatch.setattr(diagnostics, "_write", lambda event, fields: writes.append(event) or True)
    diagnostics.diagnostic("routing-safety-observation", scope="sampler-regression", reason="ready")
    assert writes == ["routing-safety-observation"]


@pytest.mark.parametrize(
    ("blockers", "mutations", "digest", "refresh"),
    [
        # A withdrawn optional prefix advances only its durable absence counter.
        ((), (), "e" * 64, True),
        # A newly learned prefix needs a route.
        ((), ("create-learned-route",), "e" * 64, True),
        ((), (), "d" * 64, False),
        # Incomplete BGP evidence never proves a route change.
        (("configured-bgp-sessions-not-established",), (), "e" * 64, False),
        (("required-bgp-prefixes-not-learned",), (), "e" * 64, False),
        (("bgp-import-policy-mismatch",), (), "e" * 64, False),
        (("foreign-route-conflict:table:10.0.0.0/24",), (), "e" * 64, False),
    ],
)
@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def test_owner_route_refresh_requires_a_complete_unblocked_route_change(
    tmp_path: Path, blockers, mutations, digest, refresh
) -> None:
    ports = build_runtime_ports(
        _runtime_config(tmp_path),
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: FakeRouteBackend(),
        data_plane_factory=FakeDataPlane,
    )
    context = RouteReconciliationContext(
        operation_id="route-op",
        cluster_id="cluster-a",
        owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
        generation_id="a" * 64,
        configuration_digest="a" * 64,
        static_routes_digest=ports.binding.static_routes_digest,
        bgp_policy_digest=ports.binding.bgp_policy_digest,
        ownership_incarnation=1,
    )
    ports.routes.store.save_route_reconciliation_receipt(
        RouteReconciliationReceipt(context=context, plan_digest="d" * 64).to_dict()
    )
    owner = CloudObservation(
        authoritative=True,
        allocation_id="allocation-a",
        observed_owner_node_id="node-a",
        former_owner_node_id="node-b",
        former_owner_compute_state=ComputeState.STOPPED,
        former_attachment_absent=True,
        candidate_attachment_exact=True,
        ownership_re_read_exact=True,
        ownership_epoch="7",
    )
    ports.cloud.observe = lambda: owner
    plan = SimpleNamespace(blocked_reasons=blockers, mutations=mutations)
    ports.routes._plan = (  # type: ignore[method-assign]
        lambda _ownership, _state, **_kwargs: plan
    )
    ports.routes._plan_digest = lambda _plan: digest  # type: ignore[method-assign]
    try:
        current = ports.routes.receipt_context()
        assert (current is not None) is (digest == "d" * 64 and not blockers and not mutations)
        assert ports.routes.route_refresh_required() is refresh

        # The evidence belongs to one sample; unavailable native observation,
        # a foreign receipt or lost ownership never carry it forward.
        def unavailable() -> LocalDataPlaneObservation:
            raise RuntimeError("local FRR is not materialized")

        observe = ports.data_plane.observe
        ports.data_plane.observe = unavailable
        assert ports.routes.receipt_context() is None
        assert ports.routes.route_refresh_required() is False
        ports.data_plane.observe = observe

        ports.cloud.observe = lambda: replace(owner, ownership_epoch="8")
        assert ports.routes.receipt_context() is None
        assert ports.routes.route_refresh_required() is False
        ports.cloud.observe = lambda: replace(owner, observed_owner_node_id="node-b")
        assert ports.routes.receipt_context() is None
        assert ports.routes.route_refresh_required() is False
    finally:
        ports.close()


class _RouteTableBackend(FakeRouteBackend):
    """One exact in-memory route table holding only ledger-managed routes."""

    def __init__(self) -> None:
        super().__init__()
        self.routes: dict[str, tuple[str, str]] = {}
        self.effects: list[RouteMutation] = []
        self.fail_next_delete = False
        self._sequence = 0

    def list_routes(self, target, ownership):
        return tuple(
            ManagedRouteSnapshot(
                route_id=route_id,
                prefix=prefix,
                allocation_id=allocation_id,
                ownership=ownership[route_id],
            )
            if route_id in ownership
            else RouteOccupancySnapshot(route_id, prefix, allocation_id, target)
            for route_id, (prefix, allocation_id) in sorted(self.routes.items())
        )

    def apply_mutation(self, mutation: RouteMutation) -> str | None:
        self.effects.append(mutation)
        if mutation.kind is RouteMutationKind.DELETE:
            assert mutation.route_id is not None
            if self.fail_next_delete:
                self.fail_next_delete = False
                raise TimeoutError("route deletion timed out")
            del self.routes[mutation.route_id]
            return None
        assert mutation.kind is RouteMutationKind.CREATE
        self._sequence += 1
        route_id = f"route-{self._sequence}"
        self.routes[route_id] = (mutation.prefix, mutation.allocation_id)
        return route_id

    def prefixes(self) -> set[str]:
        return {prefix for prefix, _allocation in self.routes.values()}

    def verify_migration_route(self, binding: VMHAMigrationRouteBinding) -> bool:
        return self.routes.get(binding.route_id) == (binding.prefix, binding.allocation_id)


@dataclass
class _BGPRefreshLab:
    """A real route runtime for one owner with an exact in-memory route table."""

    ports: VMHARuntimePorts
    backend: _RouteTableBackend
    learned: set[str]
    sessions: set[str]
    now: list[float]
    policy_digest: str


@patch.object(sdk_module, "build_credentials_file_sdk", new=lambda **_: FakeSDK())
def _bgp_refresh_lab(
    tmp_path: Path, *, approved_routes: bool = False, cloud: CloudObservation | None = None
) -> _BGPRefreshLab:
    """A required prefix plus one optional learned prefix, both currently learned."""

    config = _runtime_config(tmp_path)
    policy_json = json.dumps(
        [{"connection": "site-a", "remote_prefixes": ["10.20.0.0/16"]}],
        sort_keys=True,
        separators=(",", ":"),
    )
    policy_digest = hashlib.sha256(policy_json.encode()).hexdigest()
    generation = config["generation"]
    readiness = config["readiness"]
    runtime_binding = config["runtime_binding"]
    assert isinstance(generation, dict)
    assert isinstance(readiness, dict)
    assert isinstance(runtime_binding, dict)
    generation["logical_manifests"]["bgp_policy_json"] = policy_json
    generation["digests"]["bgp_policy"] = policy_digest
    readiness["digests"]["bgp_policy"] = policy_digest
    runtime_binding["bgp_policy_digest"] = policy_digest
    config["gateway"] = {"local_prefixes": ["10.96.0.0/13"]}
    config["connections"] = [
        {
            "name": "site-a",
            "routing_mode": "bgp",
            "tunnels": [{"name": "peer", "inner_remote_ip": "169.254.10.2", "ha_role": "active"}],
        }
    ]
    now = [1000.0]
    backend = _RouteTableBackend()
    if approved_routes:
        target = runtime_binding["route_targets"][0]
        runtime_binding["migration_routes"] = []
        for route_id, prefix in (
            ("approved-10-20", "10.20.0.0/16"),
            ("approved-101", "192.168.101.0/24"),
        ):
            backend.routes[route_id] = (prefix, "allocation-a")
            runtime_binding["migration_routes"].append(
                {
                    "allocation_id": "allocation-a",
                    "name": f"vpngw-{prefix.replace('/', '-')}",
                    "prefix": prefix,
                    "resource_revision": "1",
                    "route_id": route_id,
                    "route_target": target,
                }
            )
    ports = build_runtime_ports(
        config,
        state_dir=tmp_path / "state",
        replay_store=MemoryReplayStore(),
        credential_bundle_factory=_fake_credential_bundle,
        route_backend_factory=lambda _services: backend,
        data_plane_factory=FakeDataPlane,
        clock=lambda: now[0],
    )
    ports.cloud.observe = lambda: (
        cloud
        or CloudObservation(
            authoritative=True,
            allocation_id="allocation-a",
            observed_owner_node_id="node-a",
            former_owner_node_id="node-b",
            former_owner_compute_state=ComputeState.RUNNING,
            former_attachment_absent=True,
            candidate_attachment_exact=True,
            ownership_re_read_exact=True,
            ownership_epoch="7",
        )
    )
    baseline = ports.data_plane.observe()
    learned = {"10.20.0.0/16", "192.168.101.0/24"}
    sessions = {"peer"}

    def observe() -> LocalDataPlaneObservation:
        return replace(
            baseline,
            configured_bgp_sessions=frozenset({"peer"}),
            established_bgp_sessions=frozenset(sessions),
            learned_bgp_prefixes=frozenset(learned),
            usable_xfrm_prefixes=frozenset(learned),
            observed_bgp_policy_digest=ports.routes.expected_import_policy_digest,
        )

    ports.data_plane.observe = observe
    # The takeover hold-down ended long ago.
    ports.routes.store.save_transition(RouteTransitionState(takeover_started_at=0.0))
    return _BGPRefreshLab(ports, backend, learned, sessions, now, policy_digest)


@pytest.mark.parametrize("approved_routes", [False, True])
def test_active_owner_route_refresh_follows_learned_bgp_prefixes(
    tmp_path: Path, approved_routes: bool
) -> None:
    """A required prefix plus one optional learned prefix that is withdrawn and relearned.

    With ``approved_routes`` the deployment approved the existing routes as
    migration routes: the owner adopts them, deletes the withdrawn one, and
    must still publish a fresh route when the prefix is learned again.
    """

    lab = _bgp_refresh_lab(tmp_path, approved_routes=approved_routes)
    ports = lab.ports
    backend, learned, sessions, now = lab.backend, lab.learned, lab.sessions, lab.now
    policy_digest = lab.policy_digest
    sequence = [0]

    def refresh() -> None:
        sequence[0] += 1
        now[0] += 1.0
        action = ControllerAction(
            ActionKind.RECONCILE_ROUTES,
            f"boot-a:{sequence[0]}:reconcile-routes:node-a",
            "boot-a",
            "node-a",
            "allocation-a",
            "7",
            "a" * 64,
            DigestSet("a" * 64, ports.binding.static_routes_digest, policy_digest),
            takeover_fence_required=False,
        )
        assert ports.routes.reconcile(action) is None
        receipt = ports.routes.store.load_route_reconciliation_receipt()
        assert receipt is not None
        assert RouteReconciliationReceipt.from_mapping(receipt).context.operation_id == (
            action.operation_id
        )

    try:
        refresh()
        assert backend.prefixes() == {"10.20.0.0/16", "192.168.101.0/24"}
        if approved_routes:
            # Adopted in place, not duplicated.
            assert backend.effects == []
            assert set(ports.routes.store.load_ledger()) == {"approved-10-20", "approved-101"}
        assert ports.routes.receipt_context() is not None
        assert ports.routes.route_refresh_required() is False

        # The peer withdraws the optional prefix. Each complete observation is
        # one more stable absence observation; the route survives two of them.
        learned.discard("192.168.101.0/24")
        for observation in range(1, 4):
            assert ports.routes.receipt_context() is None
            assert ports.routes.route_refresh_required() is True
            refresh()
            expected = {"10.20.0.0/16"}
            if observation < 3:
                expected.add("192.168.101.0/24")
            assert backend.prefixes() == expected
        assert ports.routes.receipt_context() is not None
        assert ports.routes.route_refresh_required() is False

        if approved_routes:
            assert "approved-101" not in backend.routes

        # The prefix is learned again.
        learned.add("192.168.101.0/24")
        assert ports.routes.receipt_context() is None
        assert ports.routes.route_refresh_required() is True
        refresh()
        assert backend.prefixes() == {"10.20.0.0/16", "192.168.101.0/24"}
        assert backend.effects[-1].kind is RouteMutationKind.CREATE
        assert ports.routes.receipt_context() is not None
        assert ports.routes.route_refresh_required() is False

        # A session outage is unknown evidence: it holds routes and proves no change.
        sessions.clear()
        learned.discard("192.168.101.0/24")
        ports.routes.receipt_context()
        assert ports.routes.route_refresh_required() is False
    finally:
        ports.close()


@pytest.mark.parametrize("mutation_case", ["delete", "accepted-create-retracted"])
def test_unfinished_owner_route_mutation_is_recovered_without_fencing(
    tmp_path: Path, mutation_case: str
) -> None:
    """Recover failed DELETE and accepted CREATE despite a reverted BGP plan.

    The route runtime records each mutation before its backend call. A timeout
    leaves that record, so neither the live receipt nor the retained publication
    can be proven, even when a withdrawn new prefix restores the old plan. The
    controller must keep the owner forwarding (and quiescent for apply admission),
    then finish the recorded mutation with a fresh refresh instead of fencing.
    """

    from tests.unit.test_vm_ha_controller import _peer, _proven_transfer_checkpoint

    cloud = CloudObservation(
        authoritative=True,
        allocation_id="allocation-a",
        observed_owner_node_id="node-a",
        former_owner_node_id="node-b",
        former_owner_compute_state=ComputeState.STOPPED,
        former_attachment_absent=True,
        candidate_attachment_exact=True,
        ownership_re_read_exact=True,
        ownership_epoch="7",
    )
    lab = _bgp_refresh_lab(tmp_path, cloud=cloud)
    ports, backend, now = lab.ports, lab.backend, lab.now
    generation = "a" * 64
    digests = DigestSet(generation, ports.binding.static_routes_digest, lab.policy_digest)
    peer = replace(
        _peer(node_id="node-b", configured_role="passive"),
        cluster_id=ports.binding.cluster_id,
        observed_owner_id="node-a",
        generation_id=generation,
        digests=digests,
        health_valid_until=now[0] + 10_000,
        service_valid_until=now[0] + 10_000,
    )

    def observe() -> ControllerSnapshot:
        context = ports.routes.receipt_context()
        refresh_required = bool(context is None and ports.routes.route_refresh_required())
        established = ports.routes.established_context()
        pending = (
            ports.routes.pending_mutation_context()
            if context is None and established is None
            else None
        )
        return ControllerSnapshot(
            now=now[0],
            boot_id="local-boot",
            cluster_id=ports.binding.cluster_id,
            local_node_id="node-a",
            peer_node_id="node-b",
            configured_role=ConfiguredRole.ACTIVE,
            local_generation_id=generation,
            local_digests=digests,
            peer_heartbeat=peer,
            peer_received_at=now[0] - 1.0,
            apply_locked=False,
            emergency_active_only=False,
            readiness=LocalReadiness(True, True, True, True, protection_ready=True),
            cloud=cloud,
            guard_boot_id="local-boot",
            data_plane_mode=DataPlaneMode.ACTIVE,
            routes_reconciled_context=context,
            established_routes_context=established,
            route_refresh_required=refresh_required,
            pending_route_mutation_context=pending,
            route_runtime_id=ports.binding.route_runtime_id,
        )

    policy = VMHAController(peer_timeout_seconds=10.0, suspicion_seconds=5.0)
    applied: list[ControllerAction] = []
    try:
        # The owner published its routes at promotion and has settled.
        initial = ControllerAction(
            ActionKind.RECONCILE_ROUTES,
            "local-boot:0:reconcile-routes:node-a",
            "local-boot",
            "node-a",
            "allocation-a",
            "7",
            generation,
            digests,
            takeover_fence_required=False,
        )
        assert ports.routes.reconcile(initial) is None
        first = observe()
        settled = policy.decide(first, _proven_transfer_checkpoint(first))
        assert settled.state is HAState.ACTIVE and settled.forwarding_enabled
        saved = [settled.checkpoint]

        class Snapshots:
            def observe(self) -> ControllerSnapshot:
                return observe()

        class Checkpoints:
            def load(self) -> ControllerCheckpoint:
                return saved[0]

            def save(self, checkpoint: ControllerCheckpoint) -> None:
                saved[0] = checkpoint

        class Effects:
            def apply(self, action: ControllerAction) -> None:
                applied.append(action)
                if action.kind is ActionKind.RECONCILE_ROUTES:
                    assert ports.routes.reconcile(action) is None

        controller = RecoverableController(
            policy=policy,
            snapshots=Snapshots(),
            checkpoints=Checkpoints(),
            effects=Effects(),
        )

        def step(seconds: float = 1.0):
            now[0] += seconds
            return controller.step()

        resumed_operations: list[AcceptedRouteOperation] = []
        if mutation_case == "delete":
            # The third complete absence attempts DELETE and times out.
            lab.learned.discard("192.168.101.0/24")
            for _ in range(2):
                step()
                assert "192.168.101.0/24" in backend.prefixes()
            backend.fail_next_delete = True
        else:
            lab.learned.add("192.168.102.0/24")
            apply_mutation = backend.apply_mutation
            accepted = AcceptedRouteOperation(
                "fixture-create-request", "create", "fixture-cloud-operation"
            )

            def accepted_create(mutation: RouteMutation) -> str | None:
                if mutation.kind is RouteMutationKind.CREATE and mutation.prefix == (
                    "192.168.102.0/24"
                ):
                    pending = ports.routes.store.load_pending_mutation()
                    assert pending is not None
                    if pending.accepted_operation is None:
                        # Match the provider's write-before-wait boundary: the
                        # request was accepted, but its route is not visible yet.
                        ports.routes.store.checkpoint_pending_mutation(
                            pending,
                            phase=RouteMutationPhase.CREATE_ACCEPTED,
                            rollback=None,
                            accepted_operation=accepted,
                        )
                        raise TimeoutError("accepted CREATE still running")
                    assert pending.accepted_operation == accepted
                    resumed_operations.append(accepted)
                return apply_mutation(mutation)

            backend.apply_mutation = accepted_create
        failed = step()
        assert failed.action is None
        assert failed.reasons == ("owner-route-refresh-deferred",)
        assert failed.forwarding_enabled
        assert saved[0].pending_action is None
        recorded = ports.routes.store.load_pending_mutation()
        assert recorded is not None
        if mutation_case == "delete":
            assert recorded.mutation.kind is RouteMutationKind.DELETE
        else:
            assert recorded.phase is RouteMutationPhase.CREATE_ACCEPTED
            assert "192.168.102.0/24" not in backend.prefixes()
            # The old desired plan and receipt match again, but the accepted
            # request must still settle before either publication is proven.
            lab.learned.remove("192.168.102.0/24")
        assert "192.168.101.0/24" in backend.prefixes()
        assert ports.routes.receipt_context() is None
        assert ports.routes.established_context() is None
        assert ports.routes.pending_mutation_context() is not None

        # The next tick, inside the backoff: still forwarding, still quiescent.
        waiting = step()
        assert waiting.action is None
        assert waiting.state is HAState.DEGRADED
        assert waiting.reasons == ("owner-route-refresh-deferred",)
        assert waiting.forwarding_enabled
        assert saved[0].pending_action is None
        attempts = len(applied)

        # After backoff a fresh refresh settles the exact recorded mutation.
        step(5.0)
        assert len(applied) == attempts + 1
        assert applied[-1].operation_id != recorded.context.operation_id
        assert ports.routes.store.load_pending_mutation() is None
        if mutation_case == "delete":
            assert backend.prefixes() == {"10.20.0.0/16"}
        else:
            assert len(resumed_operations) == 1
            # The accepted route appeared during settlement; the normal
            # withdrawal hold-down now removes it without fencing the owner.
            for _ in range(3):
                decision = step()
                assert decision.action is None or (
                    decision.action.kind is ActionKind.RECONCILE_ROUTES
                )
            assert backend.prefixes() == {"10.20.0.0/16", "192.168.101.0/24"}
        recovered = step()
        assert recovered.action is None
        assert recovered.state is HAState.ACTIVE and recovered.forwarding_enabled
        assert recovered.reasons == ("authoritative-owner-active",)

        # A relearned prefix is published again by an ordinary refresh.
        lab.learned.add("192.168.101.0/24")
        step()
        assert backend.prefixes() == {"10.20.0.0/16", "192.168.101.0/24"}
        assert step().state is HAState.ACTIVE
        assert all(action.kind is ActionKind.RECONCILE_ROUTES for action in applied)
    finally:
        ports.close()
