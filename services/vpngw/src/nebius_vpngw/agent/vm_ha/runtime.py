"""Complete runtime ports for the explicitly enabled VM-HA controller."""

from __future__ import annotations

import copy
import fcntl
import hashlib
import ipaddress
import json
import math
import os
import re
import stat
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Protocol, cast

from nebius_vpngw.agent.enforced_routing import table_matches
from nebius_vpngw.agent.routing_guard import (
    has_table_220_rule,
    table_220_routes_from_all_json,
)
from nebius_vpngw.agent.vm_ha.apipa import PeerRoute, harmless_dhcp_route
from nebius_vpngw.agent.vm_ha.auto_healing import (
    AutoHealingPolicyStore,
    project_local_policy,
)
from nebius_vpngw.agent.vm_ha.diagnostics import quiet_routing_safety
from nebius_vpngw.agent.vm_ha.evidence import PeerEvidenceTracker
from nebius_vpngw.agent.vm_ha.models import (
    DigestSet,
    HeartbeatEvidence,
    PeerHeartbeat,
    RepairDisposition,
)
from nebius_vpngw.agent.vm_ha.mtls import ManagedMTLSStore, MTLSSnapshot
from nebius_vpngw.agent.vm_ha.transport import (
    MutualTLSConfig,
    MutualTLSPeerTransport,
    PeerStateExchange,
    ReplayStateStore,
)
from nebius_vpngw.agent.vm_ha_controller import (
    ActionKind,
    CloudObservation,
    ComputeState,
    ControllerAction,
    ControllerSnapshot,
    DataPlaneMode,
    FormerOwnerStopPending,
    LocalReadiness,
    RepairAttempt,
)
from nebius_vpngw.agent.vm_ha_controller import (
    RouteReconciliationContext as ControllerRouteContext,
)
from nebius_vpngw.deploy.route_manager import NebiusSDKRouteBackend
from nebius_vpngw.deploy.vm_ha_cloud import (
    AllocationOwner,
    ClusterCloudObservation,
    InstanceCloudState,
    NebiusSDKCloudClient,
    PendingHACloudOperation,
    VMHACloudAdapter,
    VMHACloudOperationJournal,
    vm_ha_observation_budget,
)
from nebius_vpngw.deploy.vm_ha_routes import (
    AcceptedRouteOperation,
    BGPRouteReadiness,
    LogicalStaticRouteManifest,
    ManagedRouteKind,
    ManagedRouteOwnership,
    ManagedRouteSnapshot,
    PendingRouteMutation,
    RouteMutation,
    RouteMutationKind,
    RouteMutationPhase,
    RouteOccupancySnapshot,
    RoutePlanningProgress,
    RouteReconciliationContext,
    RouteReconciliationReceipt,
    RouteReplacementCompensated,
    RouteRollbackSnapshot,
    RouteTransitionState,
    VerifiedAllocationOwnership,
    VMHARouteReconciler,
)
from nebius_vpngw.enforced_routing import bgp_import_map_name, bgp_policy_lines, compile_policies
from nebius_vpngw.ha_tunnel_policy import connection_policies, covers, tunnel_preferred
from nebius_vpngw.schema import (
    VMHAMigrationRouteBinding,
    VMHARouteTarget,
    VMHARuntimeBinding,
    VMHARuntimeNodeBinding,
)
from nebius_vpngw.vm_ha_credentials import (
    VM_HA_CREDENTIAL_MAX_BYTES,
    VMHACredentialIdentityError,
    credential_ids_from_payload,
    verify_sdk_service_account_profile,
)

from ... import ipsec_observation
from .. import underlay
from .forwarding import DestinationProtection

RUNTIME_IDENTITY_SCHEMA = "nebius-vpngw/vm-ha-runtime-identity-v1"
RUNTIME_IDENTITY_FILENAME = "runtime-identity.json"
RUNTIME_IDENTITY_PREFLIGHT_MAX_AGE_SECONDS = 60.0
_RUNTIME_IDENTITY_PROOF_MODES = {
    "online",
    "systemd-preflight",
    "systemd-controller",
}


def _default_sdk_factory(*, credentials_file_name: str) -> Any:
    from nebius.sdk import SDK

    return SDK(credentials_file_name=credentials_file_name)


def _credential_file(path: str, name: str) -> Path:
    candidate = Path(path)
    try:
        stat = candidate.lstat()
        if (
            not candidate.is_absolute()
            or candidate.is_symlink()
            or not candidate.is_file()
            or stat.st_mode & 0o077
        ):
            raise ValueError
        with candidate.open("rb"):
            pass
    except (OSError, ValueError):
        raise ValueError(f"installed VM-HA {name} is not a private readable regular file") from None
    return candidate


@dataclass(frozen=True)
class InstalledCredentialBundle:
    """One immutable root-owned installed Nebius credential file."""

    node_id: str
    generation_id: str
    bundle_digest: str
    path: Path
    service_account_id: str | None = None
    authorized_key_id: str | None = None

    def revalidate(self) -> tuple[str, str]:
        ancestors = tuple(dict.fromkeys((self.path.parent, *self.path.parents)))
        try:
            install_root_index = ancestors.index(Path("/etc/nebius-vpngw"))
        except ValueError:
            raise ValueError("installed VM-HA credentials are outside the install root") from None
        for ancestor in ancestors[: install_root_index + 1]:
            metadata = ancestor.lstat()
            if (
                not stat.S_ISDIR(metadata.st_mode)
                or metadata.st_uid != 0
                or metadata.st_mode & 0o022
            ):
                raise ValueError("installed VM-HA credential ancestors are not immutable")
        descriptor = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            metadata = os.fstat(descriptor)
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_uid != 0
                or metadata.st_mode & 0o077
                or metadata.st_nlink != 1
            ):
                raise ValueError("installed VM-HA Nebius credential file is not immutable")
            if metadata.st_size > VM_HA_CREDENTIAL_MAX_BYTES:
                raise ValueError("installed VM-HA Nebius credential file is oversized")
            digest = hashlib.sha256()
            payload = bytearray()
            remaining = VM_HA_CREDENTIAL_MAX_BYTES + 1
            while remaining and (chunk := os.read(descriptor, min(remaining, 1024 * 1024))):
                digest.update(chunk)
                payload.extend(chunk)
                remaining -= len(chunk)
            if remaining == 0:
                raise ValueError("installed VM-HA Nebius credential file is oversized")
        finally:
            os.close(descriptor)
        identity = self.path.lstat()
        if identity.st_ino != metadata.st_ino or identity.st_dev != metadata.st_dev:
            raise ValueError("installed VM-HA credential identity changed during validation")
        if digest.hexdigest() != self.bundle_digest:
            raise ValueError("installed VM-HA credential digest mismatch")
        try:
            declared_service_account_id, declared_key_id = credential_ids_from_payload(
                bytes(payload)
            )
        except VMHACredentialIdentityError:
            raise ValueError("installed VM-HA Nebius credentials are malformed")
        if (
            self.service_account_id is not None
            and declared_service_account_id != self.service_account_id
        ):
            raise ValueError("installed VM-HA credential service-account identity mismatch")
        if self.authorized_key_id is not None and declared_key_id != self.authorized_key_id:
            raise ValueError("installed VM-HA credential authorized-key identity mismatch")
        return declared_service_account_id, declared_key_id


class CredentialBundle(Protocol):
    def revalidate(self) -> tuple[str, str] | None: ...


def validate_installed_credential_bundle(
    binding: VMHARuntimeBinding,
    local: VMHARuntimeNodeBinding,
) -> InstalledCredentialBundle:
    path = Path(local.nebius_credentials_path)
    parent = path.parent
    if (
        path.name != "nebius-credentials.json"
        or parent.parent.name != local.node_id
        or parent.parent.parent.name != binding.generation_id
    ):
        raise ValueError("installed VM-HA Nebius credentials have a non-canonical path")
    bundle = InstalledCredentialBundle(
        node_id=local.node_id,
        generation_id=binding.generation_id,
        bundle_digest=parent.name,
        path=path,
        service_account_id=binding.nebius_service_account_id,
        authorized_key_id=binding.nebius_authorized_key_id,
    )
    if len(bundle.bundle_digest) != 64 or any(
        c not in "0123456789abcdef" for c in bundle.bundle_digest
    ):
        raise ValueError("installed VM-HA credential bundle identity is invalid")
    if (
        local.nebius_credentials_sha256 is not None
        and local.nebius_credentials_sha256 != bundle.bundle_digest
    ):
        raise ValueError("installed VM-HA credential bundle is not runtime-bound")
    bundle.revalidate()
    return bundle


def _compute_state(value: InstanceCloudState) -> ComputeState:
    return ComputeState(value.value)


def _atomic_write_json(path: Path, value: Mapping[str, object]) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    payload = json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n"
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def _durably_unlink(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        return
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _runtime_identity_expected_record(
    binding: VMHARuntimeBinding,
    local: VMHARuntimeNodeBinding,
    *,
    boot_id: str,
) -> dict[str, object]:
    if not all(
        (
            binding.nebius_project_id,
            binding.nebius_service_account_id,
            binding.nebius_authorized_key_id,
            local.nebius_credentials_sha256,
        )
    ):
        raise VMHACredentialIdentityError("binding-incomplete")
    runtime_binding_sha256 = hashlib.sha256(
        json.dumps(
            binding.model_dump(mode="json"),
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    return {
        "schema": RUNTIME_IDENTITY_SCHEMA,
        "state": "verified",
        "reason": "exact-current-boot",
        "boot_id": boot_id,
        "cluster_id": binding.cluster_id,
        "node_id": local.node_id,
        "generation_id": binding.generation_id,
        "configuration_digest": binding.configuration_digest,
        "static_routes_digest": binding.static_routes_digest,
        "bgp_policy_digest": binding.bgp_policy_digest,
        "runtime_binding_sha256": runtime_binding_sha256,
        "credential_path_sha256": hashlib.sha256(
            local.nebius_credentials_path.encode()
        ).hexdigest(),
        "credential_sha256": local.nebius_credentials_sha256,
        "project_id": binding.nebius_project_id,
        "service_account_id": binding.nebius_service_account_id,
        "authorized_key_id": binding.nebius_authorized_key_id,
    }


def runtime_identity_binding_is_explicit(
    binding: VMHARuntimeBinding,
    local: VMHARuntimeNodeBinding,
) -> bool:
    return all(
        (
            binding.nebius_project_id,
            binding.nebius_service_account_id,
            binding.nebius_authorized_key_id,
            local.nebius_credentials_sha256,
        )
    )


def begin_runtime_identity_preflight(*, state_dir: Path, boot_id: str) -> None:
    """Invalidate any older proof before production startup parses its binding."""

    _atomic_write_json(
        state_dir / RUNTIME_IDENTITY_FILENAME,
        {
            "schema": RUNTIME_IDENTITY_SCHEMA,
            "state": "blocked",
            "reason": "identity-proof-pending",
            "boot_id": boot_id,
        },
    )


def record_runtime_identity_migration_required(*, state_dir: Path, boot_id: str) -> None:
    _atomic_write_json(
        state_dir / RUNTIME_IDENTITY_FILENAME,
        {
            "schema": RUNTIME_IDENTITY_SCHEMA,
            "state": "migration-required",
            "reason": "apply-required",
            "boot_id": boot_id,
        },
    )


def _valid_systemd_invocation_id(value: str | None) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{32}", value) is not None


def _record_contains_expected_identity(
    record: Mapping[str, object] | None,
    expected: Mapping[str, object],
) -> bool:
    return record is not None and all(record.get(key) == value for key, value in expected.items())


def _reusable_systemd_preflight(
    record: Mapping[str, object] | None,
    expected: Mapping[str, object],
    *,
    invocation_id: str | None,
    now: float,
) -> bool:
    if not _valid_systemd_invocation_id(invocation_id) or not _record_contains_expected_identity(
        record, expected
    ):
        return False
    verified_at = record.get("verified_at") if record is not None else None
    return bool(
        record is not None
        and record.get("proof_scope") == "systemd-preflight"
        and record.get("systemd_invocation_id") == invocation_id
        and isinstance(verified_at, (int, float))
        and math.isfinite(float(verified_at))
        and 0.0 <= now - float(verified_at) <= RUNTIME_IDENTITY_PREFLIGHT_MAX_AGE_SECONDS
    )


def _read_runtime_identity_record(path: Path) -> dict[str, object] | None:
    try:
        metadata = path.lstat()
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_uid != os.geteuid()
            or stat.S_IMODE(metadata.st_mode) != 0o600
            or metadata.st_nlink != 1
        ):
            return None
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def runtime_identity_public_status(*, state_dir: Path, current_boot_id: str) -> dict[str, str]:
    """Return only a stable state/reason projection from the private proof."""

    record = _read_runtime_identity_record(state_dir / RUNTIME_IDENTITY_FILENAME)
    if record is None or record.get("schema") != RUNTIME_IDENTITY_SCHEMA:
        return {"state": "unknown", "reason": "identity-proof-unavailable"}
    if record.get("boot_id") != current_boot_id:
        return {"state": "unknown", "reason": "identity-proof-stale"}
    state = str(record.get("state") or "")
    reason = str(record.get("reason") or "")
    if state not in {"verified", "blocked", "migration-required"} or not reason:
        return {"state": "unknown", "reason": "identity-proof-invalid"}
    return {"state": state, "reason": reason}


def build_identity_bound_sdk(
    *,
    binding: VMHARuntimeBinding,
    local: VMHARuntimeNodeBinding,
    credential_bundle: CredentialBundle,
    state_dir: Path,
    boot_id: str | None,
    factory: Callable[..., Any] = _default_sdk_factory,
    identity_proof_mode: str = "online",
    systemd_invocation_id: str | None = None,
    clock: Callable[[], float] = time.time,
    cached_identity_record: Mapping[str, object] | None = None,
) -> RenewableNebiusSDK:
    """Construct an SDK only after exact current credential identity is proven."""

    if identity_proof_mode not in _RUNTIME_IDENTITY_PROOF_MODES:
        raise ValueError("VM-HA runtime identity proof mode is invalid")
    identity_path = state_dir / RUNTIME_IDENTITY_FILENAME
    explicit_identity = runtime_identity_binding_is_explicit(binding, local)
    if not explicit_identity:
        if boot_id is not None:
            record_runtime_identity_migration_required(state_dir=state_dir, boot_id=boot_id)
            raise VMHACredentialIdentityError("migration-required")
        return RenewableNebiusSDK(
            local.nebius_credentials_path,
            factory=factory,
            credential_check=credential_bundle.revalidate,
        )

    assert boot_id is not None
    expected = _runtime_identity_expected_record(binding, local, boot_id=boot_id)
    cached = (
        dict(cached_identity_record)
        if cached_identity_record is not None
        else _read_runtime_identity_record(identity_path)
    )
    now = clock()
    if not math.isfinite(now):
        raise ValueError("VM-HA runtime identity clock is invalid")
    reuse_preflight = bool(
        identity_proof_mode == "systemd-controller"
        and _reusable_systemd_preflight(
            cached,
            expected,
            invocation_id=systemd_invocation_id,
            now=now,
        )
    )
    verify_online = not reuse_preflight
    try:
        sdk = RenewableNebiusSDK(
            local.nebius_credentials_path,
            factory=factory,
            credential_check=credential_bundle.revalidate,
            expected_service_account_id=(
                binding.nebius_service_account_id if verify_online else None
            ),
            expected_project_id=binding.nebius_project_id if verify_online else None,
        )
    except Exception as error:
        reason = (
            error.reason
            if isinstance(error, VMHACredentialIdentityError)
            else "credential-validation-failed"
        )
        _atomic_write_json(
            identity_path,
            {
                "schema": RUNTIME_IDENTITY_SCHEMA,
                "state": "blocked",
                "reason": reason,
                "boot_id": boot_id,
                "cluster_id": binding.cluster_id,
                "node_id": local.node_id,
                "generation_id": binding.generation_id,
            },
        )
        raise VMHACredentialIdentityError(reason) from None
    proof_record = {
        **expected,
        "proof_scope": (
            "systemd-preflight"
            if identity_proof_mode == "systemd-preflight"
            and _valid_systemd_invocation_id(systemd_invocation_id)
            else "controller-start"
            if reuse_preflight
            else "online-start"
        ),
        "verified_at": cached.get("verified_at") if reuse_preflight and cached is not None else now,
    }
    if (
        identity_proof_mode == "systemd-preflight"
        and _valid_systemd_invocation_id(systemd_invocation_id)
    ) or reuse_preflight:
        proof_record["systemd_invocation_id"] = systemd_invocation_id
    if reuse_preflight:
        proof_record["consumed_at"] = now
    try:
        _atomic_write_json(identity_path, proof_record)
    except Exception:
        sdk.close()
        raise
    return sdk


class RenewableNebiusSDK:
    """Own exactly one renewable SDK and close its background resources."""

    def __init__(
        self,
        credentials_file_name: str,
        *,
        factory: Callable[..., Any] = _default_sdk_factory,
        credential_check: Callable[[], object] | None = None,
        expected_service_account_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        credentials = _credential_file(credentials_file_name, "Nebius credentials")
        if credential_check is not None:
            credential_check()
        self.client: Any | None = None
        self._closed = False
        try:
            self.client = factory(credentials_file_name=str(credentials))
            if self.client is None or not callable(getattr(self.client, "sync_close", None)):
                raise RuntimeError("Nebius SDK does not provide the required synchronous lifecycle")
            if expected_service_account_id is not None:
                if expected_project_id is None:
                    raise VMHACredentialIdentityError("binding-incomplete")
                verify_sdk_service_account_profile(
                    self.client,
                    expected_service_account_id=expected_service_account_id,
                    expected_project_id=expected_project_id,
                )
        except Exception:
            if self.client is not None and callable(getattr(self.client, "sync_close", None)):
                try:
                    self.client.sync_close()
                except Exception:
                    pass
            self._closed = True
            raise

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            assert self.client is not None
            self.client.sync_close()

    def __enter__(self) -> RenewableNebiusSDK:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()


class BoundCloudRuntime:
    """Map the strict SDK adapter to controller observations and effects."""

    def __init__(
        self,
        binding: VMHARuntimeBinding,
        local: VMHARuntimeNodeBinding,
        peer: VMHARuntimeNodeBinding,
        adapter: VMHACloudAdapter,
        *,
        peer_binding_provider: Callable[[], VMHARuntimeNodeBinding] | None = None,
        settle_cloud_operation: Callable[[str | None, str | None], None] = lambda _id, _kind: None,
        poll_stop_operation: Callable[[str, str], None] | None = None,
    ) -> None:
        self._settle_cloud_operation = settle_cloud_operation
        self._poll_stop_operation = poll_stop_operation
        self.binding = binding
        self.local = local
        self.peer = peer
        self.adapter = adapter
        self._peer_binding_provider = peer_binding_provider
        self._attach_started_revision: str | None = None
        self._confirmed_candidate_revision: str | None = None

    def settle_pending_action(self, action: ControllerAction | None) -> None:
        if (
            action is not None
            and action.kind is ActionKind.STOP_FORMER_OWNER
            and self._poll_stop_operation is not None
        ):
            try:
                self._poll_stop_operation(action.operation_id, self._current_peer().compute_id)
            except PendingHACloudOperation as error:
                raise FormerOwnerStopPending(str(error)) from error
            return
        kinds = {
            ActionKind.STOP_FORMER_OWNER: "stop-instance",
            ActionKind.DETACH_FORMER_ATTACHMENT: "set-alias-absent",
            ActionKind.DETACH_CANDIDATE_FOR_REPROOF: "set-alias-absent",
            ActionKind.ATTACH_CANDIDATE: "set-alias-present",
        }
        self._settle_cloud_operation(
            None if action is None else action.operation_id,
            None if action is None else kinds.get(action.kind),
        )

    @property
    def allocation_id(self) -> str:
        return self.binding.shared_allocation_id

    @staticmethod
    def _owner(node: VMHARuntimeNodeBinding) -> AllocationOwner:
        return AllocationOwner(node.compute_id, node.network_interface_name)

    def _current_peer(self) -> VMHARuntimeNodeBinding:
        peer = self.peer if self._peer_binding_provider is None else self._peer_binding_provider()
        expected = self.peer.model_dump(exclude={"compute_id"})
        observed = peer.model_dump(exclude={"compute_id"})
        if expected != observed or not peer.compute_id:
            raise RuntimeError("live VM-HA peer binding changed outside replacement authority")
        return peer

    def _cluster(
        self,
        peer: VMHARuntimeNodeBinding | None = None,
    ) -> ClusterCloudObservation:
        peer = self._current_peer() if peer is None else peer
        return self.adapter.observe_cluster(
            allocation_id=self.allocation_id,
            former_owner=self._owner(peer),
            candidate=self._owner(self.local),
            # A disappeared non-owner must not crash the serving owner's
            # observer before replacement inhibition can be installed. The
            # adapter requires fresh exact local ownership and represents the
            # absent peer as UNKNOWN, preserving mandatory takeover fencing.
            allow_missing_former=True,
        )

    def observe(self) -> CloudObservation:
        peer = self._current_peer()
        observed = self._cluster(peer)
        owner = observed.allocation.owner
        owner_id = None
        for node in (self.local, peer):
            if owner == self._owner(node):
                owner_id = node.node_id
        if owner is not None and owner_id is None:
            raise RuntimeError("shared allocation has an unexpected Compute owner")
        # Transfers retain raw candidate Compute revisions. An exact existing
        # owner may retain its established epoch across a prepared SG-only CAS;
        # alias/spec changes invalidate that receipt and expose the raw revision.
        exact = observed.candidate_attachment_exact
        epoch = observed.candidate.ownership_epoch if exact else observed.candidate.resource_version
        if not exact:
            self._confirmed_candidate_revision = None
        elif self._attach_started_revision is None and self.local.role.value == "active":
            # The configured initial owner did not traverse a local transfer.
            self._confirmed_candidate_revision = epoch
        return CloudObservation(
            authoritative=True,
            allocation_id=self.allocation_id,
            observed_owner_node_id=owner_id,
            former_owner_node_id=peer.node_id,
            former_owner_compute_state=_compute_state(observed.former.state),
            former_attachment_absent=observed.former_attachment_absent,
            candidate_attachment_exact=exact,
            ownership_re_read_exact=exact,
            ownership_epoch=epoch,
            former_attachment_exact=observed.former_attachment_exact,
            candidate_attachment_absent=observed.candidate_attachment_absent,
            observed_owner_epoch=(
                epoch
                if owner_id == self.local.node_id
                else observed.former.ownership_epoch
                if owner_id == peer.node_id
                else ""
            ),
        )

    def stop_former(self, action: ControllerAction) -> None:
        self.settle_pending_action(action)
        peer = self._current_peer()
        observation = self.observe()
        if observation.former_owner_compute_state is ComputeState.STOPPED:
            return
        if not (
            observation.observed_owner_node_id == peer.node_id
            and observation.ownership_epoch == action.ownership_epoch
        ):
            raise RuntimeError("former-owner stop authority changed before the effect")
        if observation.former_owner_compute_state is ComputeState.STOPPING:
            raise FormerOwnerStopPending("former owner is STOPPING")
        try:
            stopped = self.adapter.request_stop(peer.compute_id, action.operation_id)
        except PendingHACloudOperation as error:
            raise FormerOwnerStopPending(str(error)) from error
        if not stopped:
            raise FormerOwnerStopPending("former owner Stop is awaiting confirmation")

    def detach_former(self, action: ControllerAction) -> None:
        self.settle_pending_action(action)
        peer = self._current_peer()
        observation = self.observe()
        if observation.former_owner_compute_state is not ComputeState.STOPPED:
            raise RuntimeError("former owner is not STOPPED")
        if observation.former_attachment_absent:
            self.adapter.require_compute_attachment(
                self.allocation_id, self._owner(peer), present=False
            )
            return
        if not (
            observation.observed_owner_node_id == peer.node_id
            and observation.ownership_epoch == action.ownership_epoch
        ):
            raise RuntimeError("former-owner detach authority changed before the effect")
        self.adapter.require_former_attachment_absent(
            self.allocation_id,
            self._owner(peer),
            self._owner(self.local),
            action.operation_id,
        )
        self.adapter.require_compute_attachment(
            self.allocation_id, self._owner(peer), present=False
        )

    def attach_candidate(self, action: ControllerAction) -> None:
        self.settle_pending_action(action)
        observation = self.observe()
        if observation.candidate_attachment_exact:
            self.adapter.require_compute_attachment(
                self.allocation_id, self._owner(self.local), present=True
            )
            return
        if not (
            observation.observed_owner_node_id is None
            and observation.former_owner_compute_state is ComputeState.STOPPED
            and observation.former_attachment_absent
        ):
            raise RuntimeError("candidate attach requires completed former-owner fencing")
        if observation.ownership_epoch != action.ownership_epoch:
            raise RuntimeError("candidate pre-attach revision changed before the effect")
        self._attach_started_revision = action.ownership_epoch
        self._confirmed_candidate_revision = None
        self.adapter.require_candidate_attachment(
            self.allocation_id,
            self._owner(self.local),
            action.operation_id,
        )
        self.adapter.require_compute_attachment(
            self.allocation_id, self._owner(self.local), present=True
        )

    def detach_candidate_for_reproof(self, action: ControllerAction) -> None:
        self.settle_pending_action(action)
        peer = self._current_peer()
        observation = self.observe()
        if not (
            observation.former_owner_compute_state is ComputeState.STOPPED
            and observation.former_attachment_absent
            and observation.candidate_attachment_exact
            and observation.observed_owner_node_id == self.local.node_id
        ):
            raise RuntimeError("candidate detach reproof requires exact fenced ownership")
        self.adapter.require_former_attachment_absent(
            self.allocation_id,
            self._owner(self.local),
            self._owner(peer),
            action.operation_id,
        )
        self.adapter.require_compute_attachment(
            self.allocation_id,
            self._owner(self.local),
            present=False,
        )

    def confirm_candidate(self, action: ControllerAction) -> None:
        observed = self._cluster()
        revision = observed.candidate.resource_version
        if not (
            observed.former.state is InstanceCloudState.STOPPED
            and observed.former_attachment_absent
            and observed.candidate_attachment_exact
            and observed.allocation.owner == self._owner(self.local)
            and revision.isascii()
            and revision.isdecimal()
            and revision == action.ownership_epoch
        ):
            raise RuntimeError("candidate ownership is not exact after former-owner fencing")
        self._confirmed_candidate_revision = revision


def build_cloud_runtime(
    binding: VMHARuntimeBinding,
    local_node_id: str,
    sdk: Any,
    *,
    attempts: int = 6,
    poll_interval: float = 1.0,
    sleeper: Callable[[float], None] = time.sleep,
    operation_journal: VMHACloudOperationJournal | None = None,
    peer_binding_provider: Callable[[], VMHARuntimeNodeBinding] | None = None,
    state_dir: Path | None = None,
) -> BoundCloudRuntime:
    from .attachment_continuity import observe_epoch

    nodes = {node.node_id: node for node in binding.nodes}
    if local_node_id not in nodes or len(nodes) != 2:
        raise ValueError("VM-HA runtime binding does not contain the local node")
    local = nodes[local_node_id]
    peer = next(node for node in binding.nodes if node.node_id != local_node_id)
    calls = NebiusSDKCloudClient(sdk, operation_journal=operation_journal)
    adapter = VMHACloudAdapter(
        instance_reader=calls.get_instance,
        instance_stopper=calls.request_stop_instance,
        allocation_reader=calls.get_allocation,
        alias_allocation_setter=calls.set_alias_allocation,
        attempts=attempts,
        poll_interval=poll_interval,
        sleeper=sleeper,
        instance_epoch_provider=(
            None
            if state_dir is None
            else lambda instance: observe_epoch(instance, state_dir=state_dir, binding=binding)
        ),
    )
    return BoundCloudRuntime(
        binding,
        local,
        peer,
        adapter,
        peer_binding_provider=peer_binding_provider,
        settle_cloud_operation=calls.settle_pending_action,
        poll_stop_operation=lambda operation_id, instance_id: calls.poll_pending_action(
            operation_id, "stop-instance", expected_resource_id=instance_id
        ),
    )


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str = ""


CommandRunner = Callable[[Sequence[str], float], CommandResult]


def _run_command(argv: Sequence[str], timeout: float) -> CommandResult:
    completed = subprocess.run(
        list(argv),
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return CommandResult(completed.returncode, completed.stdout)


class BGPExportState(str, Enum):
    """Result of comparing complete per-peer Adj-RIB-Out evidence."""

    MATCH = "match"
    DRIFT = "drift"
    UNKNOWN = "unknown"


def _routing_hygiene_ready(
    rules: CommandResult,
    all_routes: CommandResult,
    broad_apipa: CommandResult,
    *,
    dhcp_apipa_paths_proven: bool = False,
) -> bool:
    from .diagnostics import diagnostic

    table_routes = table_220_routes_from_all_json(all_routes.stdout)
    reason = next(
        (
            reason
            for failed, reason in (
                (rules.returncode != 0, "rule-observation-unavailable"),
                (has_table_220_rule(rules.stdout), "table-220-rule-present"),
                (
                    all_routes.returncode != 0 or table_routes is None,
                    "route-observation-unavailable",
                ),
                (bool(table_routes), "table-220-route-present"),
                (broad_apipa.returncode != 0, "apipa-observation-unavailable"),
                (
                    bool(broad_apipa.stdout.strip()) and not dhcp_apipa_paths_proven,
                    "broad-apipa-route-present",
                ),
            )
            if failed
        ),
        "dhcp-apipa-paths-proven" if dhcp_apipa_paths_proven else "ready",
    )
    diagnostic("routing-safety-observation", scope="hygiene", reason=reason)
    return reason in {"ready", "dhcp-apipa-paths-proven"}


@dataclass(frozen=True)
class LocalDataPlaneObservation:
    service_healthy: bool
    forwarding_enabled: bool
    static_prefixes: frozenset[str]
    configured_bgp_sessions: frozenset[str]
    established_bgp_sessions: frozenset[str]
    learned_bgp_prefixes: frozenset[str]
    usable_xfrm_prefixes: frozenset[str]
    observed_bgp_policy_digest: str
    established_ike_sa_count: int = 0
    bgp_export_state: BGPExportState = BGPExportState.UNKNOWN
    routing_hygiene_ready: bool = True
    protection_ready: bool = False
    failed_services: tuple[str, ...] = ()
    ipsec_configuration_missing: bool = False
    static_suspended: bool | None = None


@dataclass(frozen=True)
class DataPlaneCommandSet:
    """Absolute, argument-vector-only local commands used by the runtime."""

    systemctl: str = "/usr/bin/systemctl"
    sysctl: str = "/usr/sbin/sysctl"
    vtysh: str = "/usr/bin/vtysh"
    ip: str = "/usr/sbin/ip"
    networkctl: str = "/usr/bin/networkctl"
    swanctl: str = "/usr/sbin/swanctl"
    python: str = "/usr/bin/python3"
    empty_swanctl_config: str = "/dev/null"

    def __post_init__(self) -> None:
        if any(not Path(value).is_absolute() for value in self.__dict__.values()):
            raise ValueError("VM-HA local commands must use absolute executable paths")


class LocalDataPlanePort(Protocol):
    def observe(self) -> LocalDataPlaneObservation: ...

    def install_guard(self, action: ControllerAction) -> None: ...

    def enter_passive(self, action: ControllerAction) -> None: ...

    def disable_active(self, action: ControllerAction) -> None: ...

    def repair_local(self, action: ControllerAction) -> RepairDisposition: ...

    def emergency_fence(
        self, action: ControllerAction, *, verification_timeout: float = 0.2
    ) -> None: ...

    def prepare_candidate(self, action: ControllerAction) -> None: ...

    def prepare_owner_origination(
        self, action: ControllerAction, revalidate: Callable[[], None]
    ) -> None: ...

    def enable_active(self, action: ControllerAction) -> None: ...

    def mode(self) -> DataPlaneMode: ...


def _json_object(result: CommandResult, description: str) -> object:
    if result.returncode != 0:
        raise RuntimeError(f"unable to observe local {description}")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"local {description} observation is malformed") from None


def _json_or_text(result: CommandResult, description: str) -> object:
    """Accept iproute2 XFRM output across JSON-capable and text-only builds."""

    if result.returncode != 0:
        raise RuntimeError(f"unable to observe local {description}")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return result.stdout


def _recursive_values(value: object, key_names: frozenset[str]) -> set[str]:
    found: set[str] = set()
    if isinstance(value, Mapping):
        for key, item in value.items():
            if str(key) in key_names and isinstance(item, (str, int)):
                found.add(str(item))
            found.update(_recursive_values(item, key_names))
    elif isinstance(value, list):
        for item in value:
            found.update(_recursive_values(item, key_names))
    return found


def _established_bgp_sessions(value: object) -> set[str]:
    established: set[str] = set()
    if isinstance(value, Mapping):
        state = next(
            (str(value[key]).lower() for key in ("state", "bgpState", "peerState") if key in value),
            "",
        )
        if state == "established":
            peer = next(
                (str(value[key]) for key in ("peer", "peerId", "neighbor") if key in value),
                "",
            )
            if peer:
                established.add(peer)
        for key, item in value.items():
            if isinstance(item, Mapping):
                nested_state = next(
                    (
                        str(item[state_key]).lower()
                        for state_key in ("state", "bgpState", "peerState")
                        if state_key in item
                    ),
                    "",
                )
                if nested_state == "established":
                    try:
                        ipaddress.ip_address(str(key))
                    except ValueError:
                        pass
                    else:
                        established.add(str(key))
            established.update(_established_bgp_sessions(item))
    elif isinstance(value, list):
        for item in value:
            established.update(_established_bgp_sessions(item))
    return established


def _configured_bgp_summary_sessions(value: object) -> frozenset[str] | None:
    """Return the exact configured IPv4 peer set from an FRR summary."""

    if not isinstance(value, Mapping):
        return None
    # FRR emits an exact empty object when no BGP instance or peer is
    # configured. That is the expected summary for a static-only gateway, not
    # malformed evidence. Keep every other incomplete shape fail-closed.
    if not value:
        return frozenset()
    ipv4_unicast = value.get("ipv4Unicast")
    if not isinstance(ipv4_unicast, Mapping):
        return None
    peers = ipv4_unicast.get("peers")
    if not isinstance(peers, Mapping):
        return None
    configured: set[str] = set()
    for peer, details in peers.items():
        if not isinstance(details, Mapping):
            return None
        try:
            address = ipaddress.ip_address(str(peer))
        except ValueError:
            return None
        if address.version != 4:
            return None
        configured.add(str(address))
    return frozenset(configured)


def _confirmed_down_bgp_sessions(value: object) -> frozenset[str]:
    """Only explicit FRR FSM states prove down; absence/malformed is unknown."""
    configured = _configured_bgp_summary_sessions(value)
    if not configured or not isinstance(value, Mapping):
        return frozenset()
    peers = value["ipv4Unicast"]["peers"]
    down = {"Idle", "Connect", "Active", "OpenSent", "OpenConfirm", "Clearing", "Deleted"}
    return frozenset(
        peer
        for peer in configured
        if isinstance(peers[peer].get("state"), str) and peers[peer]["state"] in down
    )


def _learned_bgp_prefixes(value: object) -> set[str]:
    # FRR emits {} for an empty table, including before initial convergence.
    # Other incomplete shapes cannot establish absence or authorize withdrawal.
    if isinstance(value, Mapping) and not value:
        return set()
    if not isinstance(value, Mapping) or not isinstance(value.get("routes"), Mapping):
        raise RuntimeError("FRR RIB observation is malformed")
    learned: set[str] = set()
    for prefix, paths in value["routes"].items():
        try:
            normalized = ipaddress.IPv4Network(str(prefix), strict=False)
        except ValueError as error:
            raise RuntimeError("FRR RIB prefix is malformed") from error
        if (
            not isinstance(paths, list)
            or not paths
            or any(not isinstance(p, Mapping) for p in paths)
        ):
            raise RuntimeError("FRR RIB paths are incomplete")
        learned.add(str(normalized))
    return learned


def _xfrm_if_ids(value: object) -> set[str]:
    raw = _recursive_values(value, frozenset({"if_id", "ifId"}))
    if isinstance(value, str):
        raw.update(re.findall(r"\bif_id\s+(0[xX][0-9a-fA-F]+|[0-9]+)\b", value))
    normalized: set[str] = set()
    for item in raw:
        try:
            interface_id = int(item, 0)
        except ValueError:
            continue
        if interface_id > 0:
            normalized.add(str(interface_id))
    return normalized


def _ike_sa_ids(raw: str) -> tuple[str, ...]:
    """Extract exact IKE identities from the shared complete inventory."""
    try:
        return tuple(sa.unique_id for sa in ipsec_observation.Inventory.from_json(raw).sas)
    except ValueError as error:
        raise RuntimeError("local IKE SA observation is incomplete") from error


def _usable_xfrm_devices(links: object, state: object, policies: object) -> set[str]:
    if (
        not isinstance(links, list)
        or not isinstance(state, (list, str))
        or not isinstance(policies, (list, str))
    ):
        return set()
    active_if_ids = _xfrm_if_ids(state) & _xfrm_if_ids(policies)
    devices: set[str] = set()
    for link in links:
        if not isinstance(link, Mapping):
            continue
        if_name = link.get("ifname")
        link_info = link.get("linkinfo")
        if not isinstance(if_name, str) or not isinstance(link_info, Mapping):
            continue
        info_data = link_info.get("info_data")
        if not isinstance(info_data, Mapping):
            continue
        if_id = info_data.get("if_id", info_data.get("ifId"))
        link_if_ids = _xfrm_if_ids({"if_id": if_id})
        if if_name.startswith("xfrm") and bool(link_if_ids & active_if_ids):
            devices.add(if_name)
    return devices


def _policy_digest(value: Mapping[str, Iterable[str]], enforced: dict | None = None) -> str:
    normalized = {
        peer: sorted(str(ipaddress.ip_network(prefix, strict=True)) for prefix in prefixes)
        for peer, prefixes in sorted(value.items())
    }
    payload = {"prefixes": normalized, "enforced": enforced} if enforced else normalized
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
    ).hexdigest()


def _enforced_import_policy(running_config: str, sessions: frozenset[str]) -> dict:
    """Fingerprint all clauses of each bound enforcement map and its filters."""
    maps: dict[str, list[list[str]]] = {}
    lists: dict[str, list[str]] = {}
    bindings: dict[str, str] = {}
    active: list[str] | None = None
    for raw in running_config.splitlines():
        line = raw.strip()
        match = re.fullmatch(r"route-map (\S+) (permit|deny) (\d+)", line)
        if match:
            active = [line]
            maps.setdefault(match[1], []).append(active)
        elif line.startswith("!") or (raw and not raw[0].isspace()):
            active = None
        elif active and line and line != "exit":
            active.append(line)
        match = re.fullmatch(r"ip prefix-list (\S+) (.*)", line)
        if match:
            lists.setdefault(match[1], []).append(match[2])
        match = re.fullmatch(r"neighbor (\S+) route-map (\S+) in", line)
        if match and match[1] in sessions:
            if match[1] in bindings:
                raise RuntimeError("FRR import route-map binding is ambiguous")
            bindings[match[1]] = match[2]
    result = {}
    for peer, name in sorted(bindings.items()):
        if not name.startswith("ENFORCED-"):
            continue
        # FRR serializes independent match/set commands in its own order.
        # Normalize only within each clause: preserve sequence, permit/deny,
        # command multiplicity and which clause owns every action.
        clauses = [line for entry in maps.get(name, []) for line in (entry[0], *sorted(entry[1:]))]
        filters = {}
        for clause in clauses:
            if clause.startswith("match ip address prefix-list "):
                for identifier in clause.split()[4:]:
                    filters[identifier] = lists.get(identifier, [])
        result[peer] = {"name": name, "clauses": clauses, "filters": filters}
    return result


def _observed_import_policy_digest(running_config: str, sessions: frozenset[str]) -> str:
    prefix_lists: dict[str, list[str]] = {}
    bindings: dict[str, str] = {}
    for raw_line in running_config.splitlines():
        line = raw_line.strip()
        match = re.fullmatch(r"ip prefix-list (\S+) seq \d+ permit (\S+)", line)
        if match:
            prefix_lists.setdefault(match.group(1), []).append(match.group(2))
            continue
        match = re.fullmatch(r"neighbor (\S+) prefix-list (\S+) in", line)
        if match:
            peer, list_name = match.groups()
            if peer in bindings and bindings[peer] != list_name:
                raise RuntimeError("FRR import policy has ambiguous neighbor bindings")
            bindings[peer] = list_name
    if set(bindings) - sessions:
        raise RuntimeError("FRR import policy contains an unexpected VM-HA neighbor")
    policy: dict[str, Iterable[str]] = {}
    for peer in sessions:
        list_name = bindings.get(peer)
        policy[peer] = () if list_name is None else prefix_lists.get(list_name, ())
        if list_name is not None and list_name not in prefix_lists:
            raise RuntimeError("FRR import policy references a missing prefix list")
    try:
        return _policy_digest(policy, _enforced_import_policy(running_config, sessions))
    except ValueError:
        raise RuntimeError("FRR import policy contains an invalid prefix") from None


def _advertised_bgp_prefixes(value: object) -> frozenset[str] | None:
    """Normalize one FRR advertised-routes response without guessing on malformed data."""

    if not isinstance(value, Mapping):
        return None
    total = value.get("totalPrefixCounter")
    if isinstance(total, bool) or not isinstance(total, int) or total < 0:
        return None
    routes = value.get("advertisedRoutes")
    if routes is None and total == 0:
        routes = {}
    if not isinstance(routes, Mapping):
        return None
    normalized: set[str] = set()
    try:
        for prefix in routes:
            network = ipaddress.ip_network(str(prefix), strict=False)
            if network.version != 4:
                return None
            normalized.add(str(network))
    except ValueError:
        return None
    return frozenset(normalized) if len(normalized) == total else None


def _bgp_export_state(
    expected: Mapping[str, frozenset[str]],
    observed: Mapping[str, frozenset[str]],
    *,
    configured_peers: Iterable[str] | None = None,
    confirmed_down: Iterable[str] = (),
) -> BGPExportState:
    expected_peers = set(expected)
    live_peers = set(observed) if configured_peers is None else set(configured_peers)
    if live_peers - expected_peers:
        return BGPExportState.DRIFT
    down = set(confirmed_down) & expected_peers
    if expected_peers - live_peers or set(observed) != expected_peers - down:
        return BGPExportState.UNKNOWN
    if any(observed[peer] != expected[peer] for peer in observed):
        return BGPExportState.DRIFT
    required = frozenset().union(*expected.values())
    actual = frozenset().union(*observed.values())
    if not required.issubset(actual):
        return BGPExportState.UNKNOWN
    return BGPExportState.MATCH


def _bgp_export_diagnostic(
    expected: Mapping[str, frozenset[str]],
    evidence: tuple[frozenset[str], Mapping[str, frozenset[str]]] | None,
) -> str:
    """Summarize export divergence without exposing peer or prefix values."""

    if evidence is None:
        return "observation=unavailable"
    configured, observed = evidence
    expected_peers = set(expected)
    configured_peers = set(configured)
    observed_peers = set(observed)
    shared_peers = expected_peers & observed_peers
    mismatched = sum(1 for peer in shared_peers if observed[peer] != expected[peer])
    return (
        f"expected_peers={len(expected_peers)},"
        f"configured_peers={len(configured_peers)},"
        f"observed_peers={len(observed_peers)},"
        f"missing_configured={len(expected_peers - configured_peers)},"
        f"unexpected_configured={len(configured_peers - expected_peers)},"
        f"missing_observations={len(expected_peers - observed_peers)},"
        f"unexpected_observations={len(observed_peers - expected_peers)},"
        f"mismatched_prefix_sets={mismatched},"
        f"expected_prefixes={sum(len(prefixes) for prefixes in expected.values())},"
        f"observed_prefixes={sum(len(prefixes) for prefixes in observed.values())}"
    )


def _passive_bgp_policy_matches(
    running_config: str,
    expected_peers: Iterable[str],
) -> bool:
    """Prove that every expected peer is bound only to the deny-all export map."""

    peers = frozenset(str(peer) for peer in expected_peers)
    if not peers:
        return True
    lines = {line.strip() for line in running_config.splitlines() if line.strip()}
    deny_entries = {line for line in lines if line.startswith("route-map ADVERTISE-NONE ")}
    if deny_entries != {"route-map ADVERTISE-NONE deny 10"}:
        return False
    for peer in peers:
        outbound = {
            line
            for line in lines
            if line.startswith(f"neighbor {peer} route-map ") and line.endswith(" out")
        }
        if outbound != {f"neighbor {peer} route-map ADVERTISE-NONE out"}:
            return False
    return True


class SystemDataPlaneRuntime:
    """Bounded command adapter for local service, FRR, XFRM, and forwarding truth."""

    def __init__(
        self,
        *,
        state_path: Path,
        guard_path: Path,
        materialization_path: Path | None = None,
        configured_bgp_sessions: Iterable[str],
        expected_bgp_policy_digest: str,
        expected_bgp_exports: Mapping[str, Iterable[str]] | None = None,
        bgp_export_observation_required: bool = False,
        runner: CommandRunner = _run_command,
        command_timeout: float = 5.0,
        commands: DataPlaneCommandSet = DataPlaneCommandSet(),
        routing_lock_path: Path = Path("/run/nebius-vpngw/fix-routes.lock"),
        active_preparer: Callable[[], None] | None = None,
        origination_verifier: Callable[[], bool] | None = None,
        blocked_preparer: Callable[[], None] | None = None,
        candidate_preparer: Callable[[], None] | None = None,
        inactive_static_reconciler: Callable[[ControllerAction, bool], None] | None = None,
        static_tunnel_names: tuple[str, ...] | None = None,
        tunnel_cold_passive: bool = False,
        destination_protection: DestinationProtection | None = None,
        underlay_verifier: Callable[[], bool] | None = None,
        bgp_peer_routes: tuple[PeerRoute, ...] = (),
        physical_interface: str = "",
        passive_materialization_attempts: int = 12,
        passive_materialization_interval: float = 0.5,
        bgp_export_attempts: int = 60,
        bgp_export_interval: float = 1.0,
        sleeper: Callable[[float], None] = time.sleep,
        monotonic_clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not math.isfinite(command_timeout) or command_timeout <= 0:
            raise ValueError("local command timeout must be finite and positive")
        if passive_materialization_attempts < 1:
            raise ValueError("passive materialization attempts must be positive")
        if bgp_export_attempts < 1:
            raise ValueError("BGP export attempts must be positive")
        if (
            not math.isfinite(passive_materialization_interval)
            or passive_materialization_interval < 0
        ):
            raise ValueError("passive materialization interval must be finite and non-negative")
        if not math.isfinite(bgp_export_interval) or bgp_export_interval < 0:
            raise ValueError("BGP export interval must be finite and non-negative")
        self.state_path = state_path
        self.guard_path = guard_path
        self.materialization_path = materialization_path or state_path.with_name(
            "materialization.json"
        )
        self.configured_bgp_sessions = frozenset(str(item) for item in configured_bgp_sessions)
        self.expected_bgp_policy_digest = expected_bgp_policy_digest
        expected_exports = (
            expected_bgp_exports
            if expected_bgp_exports is not None
            else {peer: () for peer in self.configured_bgp_sessions}
        )
        if set(expected_exports) != set(self.configured_bgp_sessions):
            raise ValueError("expected BGP exports must cover every configured session exactly")
        try:
            self.expected_bgp_exports = {
                str(peer): frozenset(
                    str(ipaddress.ip_network(str(prefix), strict=True)) for prefix in prefixes
                )
                for peer, prefixes in expected_exports.items()
            }
        except ValueError:
            raise ValueError("expected BGP exports contain an invalid prefix") from None
        self.bgp_export_observation_required = bgp_export_observation_required
        self.runner = runner
        self.command_timeout = command_timeout
        self.commands = commands
        self.routing_lock_path = routing_lock_path
        self.active_preparer = active_preparer
        self.underlay_verifier = underlay_verifier
        self.bgp_peer_routes = bgp_peer_routes
        self.physical_interface = physical_interface
        self.origination_verifier = origination_verifier
        self.blocked_preparer = blocked_preparer
        self.candidate_preparer = candidate_preparer
        self.inactive_static_reconciler = inactive_static_reconciler
        self.static_tunnel_names = static_tunnel_names
        self.tunnel_cold_passive = tunnel_cold_passive
        self.destination_protection = destination_protection
        self.passive_materialization_attempts = passive_materialization_attempts
        self.passive_materialization_interval = passive_materialization_interval
        self.bgp_export_attempts = bgp_export_attempts
        self.bgp_export_interval = bgp_export_interval
        self.sleeper = sleeper
        self.monotonic_clock = monotonic_clock
        self.confirmed_down_bgp_sessions: frozenset[str] = frozenset()
        self.effective_export_provider: Callable[[], dict[str, frozenset[str]]] | None = None
        self.ipsec_configuration_provider: (
            Callable[[], ipsec_observation.ConfigurationInventory | None] | None
        ) = None
        self.ipsec_configuration_observer: (
            Callable[[], ipsec_observation.ConfigurationInventory | None] | None
        ) = None
        self.ipsec_reload_preparer: Callable[[ControllerAction, float], None] | None = None
        self.observation_deadline: float | None = None

    def _missing_ipsec_configuration(
        self, *, deadline: float | None = None, observation_only: bool = False
    ) -> bool:
        provider = (
            self.ipsec_configuration_observer
            if observation_only and self.ipsec_configuration_observer is not None
            else self.ipsec_configuration_provider
        )
        if provider is None:
            raise RuntimeError("current IPsec configuration authority is unavailable")
        expected = provider()
        if expected is None or not expected.connections:
            return False
        argv = (*ipsec_observation.command(), "--configuration")
        result = self._run(*argv) if deadline is None else self._run_before(deadline, *argv)
        if result.returncode:
            raise RuntimeError("loaded IPsec configuration is unknown")
        try:
            loaded = ipsec_observation.ConfigurationInventory.from_json(result.stdout)
        except (ValueError, TypeError):
            raise RuntimeError("loaded IPsec configuration is incomplete") from None
        return not loaded.includes(expected)

    def _write_guard(self, action: ControllerAction, mode: DataPlaneMode) -> None:
        _atomic_write_json(
            self.guard_path,
            {
                "schema": "nebius-vpngw/vm-ha-status-v1",
                "guard_boot_id": action.boot_id,
                "data_plane_mode": mode.value,
                "installed_at": time.time(),
                "generation_id": action.generation_id,
                "allocation_id": action.allocation_id,
                "node_id": action.target_node_id,
                "digests": asdict(action.digests),
            },
        )

    def _write_state(self, action: ControllerAction, mode: DataPlaneMode) -> None:
        _atomic_write_json(
            self.state_path,
            {
                "boot_id": action.boot_id,
                "mode": mode.value,
                "operation_id": action.operation_id,
                "schema": "nebius-vpngw/vm-ha-data-plane-v1",
            },
        )

    def _run(self, *argv: str) -> CommandResult:
        try:
            remaining = self.command_timeout
            from ..local_commands import CURRENT

            budget = CURRENT.get()
            if budget is not None:
                remaining = min(remaining, budget.deadline - self.monotonic_clock())
                if remaining <= 0:
                    raise TimeoutError
            if self.observation_deadline is not None:
                remaining = min(remaining, self.observation_deadline - self.monotonic_clock())
                if remaining <= 0:
                    raise TimeoutError
            return self.runner(argv, remaining)
        except (OSError, subprocess.SubprocessError, TimeoutError):
            raise RuntimeError("bounded local data-plane command failed") from None

    def _effect_sleep(self, delay: float) -> None:
        from ..local_commands import CURRENT

        budget = CURRENT.get()
        if budget is not None:
            remaining = budget.deadline - self.monotonic_clock()
            if remaining <= 0:
                raise TimeoutError("activation observation deadline expired")
            delay = min(delay, remaining)
        self.sleeper(delay)

    def _run_before(self, deadline: float, *argv: str) -> CommandResult:
        from ..local_commands import CURRENT

        budget = CURRENT.get()
        if budget is not None:
            deadline = min(deadline, budget.deadline)
        remaining = deadline - self.monotonic_clock()
        if remaining <= 0:
            raise TimeoutError
        try:
            result = self.runner(argv, min(self.command_timeout, remaining))
            if self.monotonic_clock() >= deadline:
                raise TimeoutError
            return result
        except (OSError, subprocess.SubprocessError, TimeoutError):
            raise RuntimeError("bounded local repair command failed") from None

    def _forwarding(self) -> bool:
        result = self._run(self.commands.sysctl, "-n", "net.ipv4.ip_forward")
        if result.returncode != 0 or result.stdout.strip() not in {"0", "1"}:
            raise RuntimeError("local forwarding state is unavailable")
        return result.stdout.strip() == "1"

    def _observe_bgp_exports(
        self,
        *,
        configured_sessions: Iterable[str] | None = None,
        established_sessions: Iterable[str] | None = None,
        confirmed_down: Iterable[str] = (),
    ) -> tuple[frozenset[str], dict[str, frozenset[str]]] | None:
        self.confirmed_down_bgp_sessions = frozenset(confirmed_down)
        if not self.expected_bgp_exports and not self.bgp_export_observation_required:
            return frozenset(), {}
        configured = (
            frozenset(configured_sessions) if configured_sessions is not None else frozenset()
        )
        established = (
            frozenset(established_sessions) if established_sessions is not None else frozenset()
        )
        if configured_sessions is None or established_sessions is None:
            summary_result = self._run(
                self.commands.vtysh,
                "-c",
                "show bgp summary json",
            )
            if summary_result.returncode != 0:
                return None
            try:
                summary = json.loads(summary_result.stdout)
            except json.JSONDecodeError:
                return None
            configured_summary = _configured_bgp_summary_sessions(summary)
            if configured_summary is None:
                return None
            configured = configured_summary
            established = frozenset(_established_bgp_sessions(summary)) & configured
            self.confirmed_down_bgp_sessions = _confirmed_down_bgp_sessions(summary)
        observed: dict[str, frozenset[str]] = {}
        for peer in sorted(established):
            result = self._run(
                self.commands.vtysh,
                "-c",
                f"show bgp ipv4 unicast neighbors {peer} advertised-routes json",
            )
            if result.returncode != 0:
                continue
            try:
                prefixes = _advertised_bgp_prefixes(json.loads(result.stdout))
            except json.JSONDecodeError:
                prefixes = None
            if prefixes is not None:
                observed[peer] = prefixes
        return configured, observed

    def _expected_exports_for_mode(self, mode: DataPlaneMode) -> dict[str, frozenset[str]]:
        if mode in {DataPlaneMode.ACTIVE, DataPlaneMode.ORIGINATING}:
            return (
                self.effective_export_provider()
                if self.effective_export_provider is not None
                else dict(self.expected_bgp_exports)
            )
        return {peer: frozenset() for peer in self.expected_bgp_exports}

    def _passive_bgp_exports_proven(self) -> bool:
        """Prove zero current exports without requiring every peer to be established."""

        summary_result = self._run(
            self.commands.vtysh,
            "-c",
            "show bgp summary json",
        )
        if summary_result.returncode != 0:
            return False
        try:
            summary = json.loads(summary_result.stdout)
        except json.JSONDecodeError:
            return False
        configured = _configured_bgp_summary_sessions(summary)
        if configured is None or configured != frozenset(self.expected_bgp_exports):
            return False
        running = self._run(self.commands.vtysh, "-c", "show running-config")
        if running.returncode != 0 or not _passive_bgp_policy_matches(
            running.stdout,
            configured,
        ):
            return False
        established = frozenset(_established_bgp_sessions(summary)) & configured
        if configured - established != _confirmed_down_bgp_sessions(summary):
            return False
        for peer in sorted(established):
            result = self._run(
                self.commands.vtysh,
                "-c",
                f"show bgp ipv4 unicast neighbors {peer} advertised-routes json",
            )
            if result.returncode != 0:
                return False
            try:
                prefixes = _advertised_bgp_prefixes(json.loads(result.stdout))
            except json.JSONDecodeError:
                return False
            if prefixes != frozenset():
                return False
        return True

    def _require_bgp_exports(self, mode: DataPlaneMode) -> None:
        expected = self._expected_exports_for_mode(mode)
        state = BGPExportState.UNKNOWN
        evidence: tuple[frozenset[str], dict[str, frozenset[str]]] | None = None
        for attempt in range(1, self.bgp_export_attempts + 1):
            evidence = self._observe_bgp_exports()
            state = (
                BGPExportState.UNKNOWN
                if evidence is None
                else _bgp_export_state(
                    expected,
                    evidence[1],
                    configured_peers=evidence[0],
                    confirmed_down=self.confirmed_down_bgp_sessions,
                )
            )
            if state is BGPExportState.MATCH:
                return
            if (
                mode in {DataPlaneMode.BLOCKED, DataPlaneMode.PASSIVE}
                and state is BGPExportState.UNKNOWN
                and self._passive_bgp_exports_proven()
            ):
                return
            if attempt < self.bgp_export_attempts:
                self._effect_sleep(self.bgp_export_interval)
        raise RuntimeError(
            f"{mode.value} BGP advertisements are {state.value}; exact evidence is required "
            f"({_bgp_export_diagnostic(expected, evidence)})"
        )

    def observe(
        self,
        *,
        active_export_alternatives: tuple[Mapping[str, frozenset[str]], ...] = (),
    ) -> LocalDataPlaneObservation:
        failed_services = []
        services = True
        self.confirmed_services = False
        for service in ("strongswan", "frr"):
            status = self._run(
                self.commands.systemctl, "show", service, "--property=ActiveState", "--value"
            )
            if status.returncode or status.stdout.strip() not in {
                "active",
                "inactive",
                "failed",
                "activating",
                "deactivating",
            }:
                raise RuntimeError("daemon state is unknown")
            if status.stdout.strip() in {"inactive", "failed"}:
                services = False
                if status.stdout.strip() == "failed":
                    failed_services.append(service)
            elif status.stdout.strip() != "active":
                raise RuntimeError("daemon state is transitional")
        self.confirmed_services = services
        configuration_missing = bool(
            services
            and self.mode()
            in {DataPlaneMode.ACTIVE, DataPlaneMode.PASSIVE, DataPlaneMode.ORIGINATING}
            and self.ipsec_configuration_provider is not None
            and self._missing_ipsec_configuration(observation_only=True)
        )
        if not services or configuration_missing:
            return LocalDataPlaneObservation(
                False,
                self._forwarding(),
                frozenset(),
                frozenset(),
                frozenset(),
                frozenset(),
                frozenset(),
                "",
                failed_services=tuple(failed_services),
                ipsec_configuration_missing=configuration_missing,
                protection_ready=self.destination_protection is not None
                and self.destination_protection.ready(),
            )
        summary = _json_object(
            self._run(self.commands.vtysh, "-c", "show bgp summary json"), "FRR session state"
        )
        rib = _json_object(
            self._run(self.commands.vtysh, "-c", "show bgp ipv4 unicast json"), "FRR RIB"
        )
        all_routes = self._run(
            self.commands.ip,
            "-j",
            "-4",
            "route",
            "show",
            "table",
            "all",
        )
        routes = _json_object(all_routes, "routes")
        rules = self._run(self.commands.ip, "rule", "show")
        broad_apipa = self._run(self.commands.ip, "route", "show", "169.254.0.0/16")
        xfrm = _json_or_text(self._run(self.commands.ip, "-j", "xfrm", "state"), "XFRM state")
        xfrm_policies = _json_or_text(
            self._run(self.commands.ip, "-j", "xfrm", "policy"), "XFRM policy"
        )
        xfrm_links = _json_object(
            self._run(self.commands.ip, "-d", "-j", "link", "show", "type", "xfrm"),
            "XFRM interfaces",
        )
        running_config = self._run(self.commands.vtysh, "-c", "show running-config")
        if running_config.returncode != 0:
            raise RuntimeError("unable to observe current FRR import policy")
        configured = _configured_bgp_summary_sessions(summary)
        if configured is None:
            raise RuntimeError("FRR configured peer state is malformed")
        established = frozenset(_established_bgp_sessions(summary)) & configured
        export_evidence = self._observe_bgp_exports(
            configured_sessions=configured,
            established_sessions=established,
            confirmed_down=_confirmed_down_bgp_sessions(summary),
        )
        advertised = {} if export_evidence is None else export_evidence[1]
        established_ike_sa_count = 0
        static_suspended = None
        if self.tunnel_cold_passive:
            listed_sas = self._run(*ipsec_observation.command())
            if listed_sas.returncode != 0:
                raise RuntimeError("unable to observe local IKE SA state")
            established_ike_sa_count = len(_ike_sa_ids(listed_sas.stdout))
            static_suspended = self._static_suspension(listed_sas.stdout)
        learned = _learned_bgp_prefixes(rib)
        static_prefixes: set[str] = set()
        usable_xfrm: set[str] = set()
        usable_xfrm_devices = _usable_xfrm_devices(xfrm_links, xfrm, xfrm_policies)
        enforced_policies = (
            self.destination_protection.policies if self.destination_protection else ()
        )
        if isinstance(routes, list):
            for route in routes:
                if not isinstance(route, Mapping):
                    continue
                prefix = route.get("dst")
                device = route.get("dev")
                gateway = route.get("gateway")
                bgp_path_ready = route.get("protocol") != "bgp" or (
                    isinstance(gateway, str)
                    and gateway in established
                    and not route.get("nexthops")
                )
                if isinstance(prefix, str):
                    try:
                        network = ipaddress.ip_network(
                            "0.0.0.0/0" if prefix == "default" else prefix, strict=False
                        )
                    except ValueError:
                        continue
                    owner = next(
                        (p for p in enforced_policies if str(network) in p.enforced_destinations),
                        None,
                    )
                    table = owner.enforced_table if owner else 254
                    if not table_matches(route, table) or (
                        owner and device not in {p.interface for p in owner.paths}
                    ):
                        continue
                    static_prefixes.add(str(network))
                    if (
                        network.version == 4
                        and isinstance(device, str)
                        and device in usable_xfrm_devices
                        and bgp_path_ready
                    ):
                        usable_xfrm.add(str(network))
        mode = self.mode()
        export_state = _bgp_export_state(
            self._expected_exports_for_mode(mode),
            advertised,
            configured_peers=configured,
            confirmed_down=self.confirmed_down_bgp_sessions,
        )
        if mode is DataPlaneMode.ACTIVE and export_state is BGPExportState.DRIFT:
            # Only the isolated health sampler supplies these canonical policies.
            # Compare the same fresh native evidence, never infer health from
            # pending intent or relax passive exports and operation completion.
            if any(
                _bgp_export_state(
                    expected,
                    advertised,
                    configured_peers=configured,
                    confirmed_down=self.confirmed_down_bgp_sessions,
                )
                is BGPExportState.MATCH
                for expected in active_export_alternatives
            ):
                export_state = BGPExportState.MATCH
        dhcp_apipa_paths_proven = False
        if (
            mode in (DataPlaneMode.PASSIVE, DataPlaneMode.ORIGINATING, DataPlaneMode.ACTIVE)
            and self.configured_bgp_sessions
            and not self.tunnel_cold_passive
            and not self.static_tunnel_names
            and self.destination_protection is not None
            and broad_apipa.returncode == 0
            and broad_apipa.stdout.strip()
        ):
            try:
                enforced = frozenset(
                    p for policy in enforced_policies for p in policy.enforced_destinations
                )
                protected = self.destination_protection.protected_prefixes() | (
                    frozenset(learned) - enforced
                )
                owned_rules = self.destination_protection.enforced()
                dhcp_apipa_paths_proven = harmless_dhcp_route(
                    peers=self.bgp_peer_routes,
                    configured_peers=self.configured_bgp_sessions,
                    interface=self.physical_interface,
                    protected_prefixes=protected,
                    routes=routes,
                    links=xfrm_links,
                    run=self._run,
                    ip_command=self.commands.ip,
                    networkctl_command=self.commands.networkctl,
                    owned_rule=owned_rules.owns_rule if owned_rules.read() else None,
                )
            except (OSError, RuntimeError, ValueError):
                pass  # Unknown destination ownership remains fail-closed.
        return LocalDataPlaneObservation(
            service_healthy=services,
            forwarding_enabled=self._forwarding(),
            static_prefixes=frozenset(static_prefixes),
            configured_bgp_sessions=configured,
            established_bgp_sessions=frozenset(established),
            learned_bgp_prefixes=frozenset(learned),
            usable_xfrm_prefixes=frozenset(usable_xfrm),
            observed_bgp_policy_digest=_observed_import_policy_digest(
                running_config.stdout, configured
            ),
            established_ike_sa_count=established_ike_sa_count,
            static_suspended=static_suspended,
            bgp_export_state=export_state,
            routing_hygiene_ready=_routing_hygiene_ready(
                rules, all_routes, broad_apipa, dhcp_apipa_paths_proven=dhcp_apipa_paths_proven
            )
            and self.underlay_verifier is not None
            and self.underlay_verifier(),
            protection_ready=self.destination_protection is not None
            and self.destination_protection.ready(),
            failed_services=tuple(failed_services),
        )

    def _suspend_cluster_tunnels_locked(self, *, stop_if_unavailable: bool) -> None:
        active_services = tuple(
            service
            for service in ("strongswan",)
            if self._run(self.commands.systemctl, "is-active", "--quiet", service).returncode == 0
        )
        if not active_services:
            return
        unload = self._run(
            self.commands.swanctl,
            "--load-conns",
            "--file",
            self.commands.empty_swanctl_config,
        )
        if unload.returncode != 0:
            if not stop_if_unavailable:
                raise RuntimeError("cluster tunnel configuration could not be suspended")
            # A booting charon can report its unit active before VICI accepts
            # requests. Blocked mode may stop that exact unit; passive mode may
            # not because it must remain a service-ready warm Compute standby.
            for service in active_services:
                stopped = self._run(self.commands.systemctl, "stop", service)
                if stopped.returncode != 0:
                    raise RuntimeError(
                        "cluster tunnel service could not be stopped behind the guard"
                    )
            if any(
                self._run(self.commands.systemctl, "is-active", "--quiet", service).returncode == 0
                for service in active_services
            ):
                raise RuntimeError("cluster tunnel service remained active behind the guard")
            return
        listed = self._run(*ipsec_observation.command())
        if listed.returncode != 0:
            raise RuntimeError("cluster tunnel state could not be observed")
        for ike_sa_id in _ike_sa_ids(listed.stdout):
            self._run(
                self.commands.swanctl,
                "--terminate",
                "--ike-id",
                ike_sa_id,
                "--timeout",
                "5",
            )
        remaining = self._run(*ipsec_observation.command())
        if remaining.returncode != 0:
            raise RuntimeError("cluster tunnel state could not be observed")
        if _ike_sa_ids(remaining.stdout):
            raise RuntimeError("cluster tunnel initiation could not be disabled")

    def _acquire_routing_writer(self, fd: int) -> None:
        from ..local_commands import CURRENT

        budget = CURRENT.get()
        if budget is None:
            fcntl.flock(fd, fcntl.LOCK_EX)
            return
        try:
            while True:
                remaining = budget.deadline - self.monotonic_clock()
                if remaining <= 0:
                    raise TimeoutError("activation routing writer deadline expired")
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    return
                except BlockingIOError:
                    self.sleeper(min(0.05, remaining))
        except BaseException:
            os.close(fd)
            raise

    def _set_mode(self, action: ControllerAction, mode: DataPlaneMode) -> None:
        self.routing_lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_fd = os.open(self.routing_lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        self._acquire_routing_writer(lock_fd)
        try:
            self._set_mode_locked(action, mode)
        except Exception:
            if mode is DataPlaneMode.ACTIVE:
                self._restore_blocked_authority_locked(action)
            raise
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)

    def _withdraw_bgp_exports_locked(self) -> None:
        """Install and prove deny-all exports, with service stop as the safety fallback."""

        if not self.expected_bgp_exports and not self.bgp_export_observation_required:
            return
        render_error: Exception | None = None
        if self.blocked_preparer is not None:
            try:
                self.blocked_preparer()
                self._require_bgp_exports(DataPlaneMode.BLOCKED)
                return
            except Exception as error:
                render_error = error

        stopped = self._run(self.commands.systemctl, "stop", "frr")
        active = self._run(self.commands.systemctl, "is-active", "--quiet", "frr")
        if stopped.returncode != 0 or active.returncode == 0:
            raise RuntimeError("blocked BGP export withdrawal could not be verified") from (
                render_error
            )

    def _restore_blocked_authority_locked(self, action: ControllerAction) -> None:
        from ..local_commands import CURRENT

        # Mandatory rollback retains the routing lock and must finish even when
        # the allowance for new activation effects expired. Each command still
        # has its normal native timeout.
        token = CURRENT.set(None)
        try:
            if self._forwarding():
                result = self._run(self.commands.sysctl, "-w", "net.ipv4.ip_forward=0")
                if result.returncode != 0 or self._forwarding():
                    raise RuntimeError("failed transition is not forwarding-fenced")
            self._withdraw_bgp_exports_locked()
            self._write_state(action, DataPlaneMode.BLOCKED)
            self._write_guard(action, DataPlaneMode.BLOCKED)
        finally:
            CURRENT.reset(token)

    def _set_mode_locked(self, action: ControllerAction, mode: DataPlaneMode) -> None:
        forwarding = "1" if mode is DataPlaneMode.ACTIVE else "0"
        if mode is not DataPlaneMode.ACTIVE:
            # Revoke the shared readiness authority before touching kernel or
            # tunnel state so no concurrent writer can re-enable forwarding.
            self._write_guard(action, DataPlaneMode.BLOCKED)
        else:
            if self.destination_protection is not None:
                self.destination_protection.verify()
            self._write_state(action, DataPlaneMode.BLOCKED)
        result = self._run(self.commands.sysctl, "-w", f"net.ipv4.ip_forward={forwarding}")
        if result.returncode != 0 or self._forwarding() is (mode is not DataPlaneMode.ACTIVE):
            raise RuntimeError("local forwarding postcondition was not observed")
        if mode is not DataPlaneMode.ACTIVE:
            self._withdraw_bgp_exports_locked()
        if mode is DataPlaneMode.BLOCKED:
            self._suspend_cluster_tunnels_locked(stop_if_unavailable=True)
        elif mode is DataPlaneMode.PASSIVE:
            strongswan_running = any(
                self._run(self.commands.systemctl, "is-active", "--quiet", service).returncode == 0
                for service in ("strongswan",)
            )
            if strongswan_running and not self.tunnel_cold_passive:
                load = self._run(self.commands.swanctl, "--load-all", "--noprompt")
                if load.returncode != 0:
                    raise RuntimeError("cluster tunnel configuration could not be loaded")
        try:
            self._write_state(action, mode)
            self._write_guard(action, mode)
        except Exception:
            if mode is DataPlaneMode.ACTIVE:
                self._write_guard(action, DataPlaneMode.BLOCKED)
                rollback = self._run(self.commands.sysctl, "-w", "net.ipv4.ip_forward=0")
                if rollback.returncode != 0 or self._forwarding():
                    raise RuntimeError(
                        "active authority persistence failed and forwarding rollback was not verified"
                    ) from None
            raise

    def install_guard(self, action: ControllerAction) -> None:
        self._set_mode(action, DataPlaneMode.BLOCKED)

    def enter_passive(self, action: ControllerAction) -> None:
        self._set_mode(action, DataPlaneMode.PASSIVE)
        try:
            try:
                _durably_unlink(self.materialization_path)
            except OSError:
                raise RuntimeError(
                    "prior passive materialization receipt could not be invalidated"
                ) from None
            reload_agent = self._run(
                self.commands.systemctl,
                "reload-or-restart",
                "nebius-vpngw-agent",
            )
            if reload_agent.returncode != 0:
                raise RuntimeError("passive data-plane materialization could not be requested")
            for attempt in range(1, self.passive_materialization_attempts + 1):
                materialized = self._run(
                    self.commands.python,
                    "-m",
                    "nebius_vpngw.agent.main",
                    "--vm-ha-materialized",
                )
                if materialized.returncode == 0:
                    break
                if attempt < self.passive_materialization_attempts:
                    self._effect_sleep(self.passive_materialization_interval)
            else:
                raise RuntimeError("passive data-plane materialization did not converge")
            if self.tunnel_cold_passive:
                self._suspend_passive_tunnels(action)
            self._require_bgp_exports(DataPlaneMode.PASSIVE)
        except Exception as error:
            # PASSIVE is observable controller authority, not merely a forwarding
            # setting.  If materialization or hygiene fails after the initial
            # mode write, durably return to BLOCKED so the checkpointed action is
            # replayed instead of being mistaken for complete on the next step.
            try:
                from ..local_commands import CURRENT

                token = CURRENT.set(None)
                try:
                    self._set_failed_passive_blocked(action)
                finally:
                    CURRENT.reset(token)
            except Exception:
                raise RuntimeError(
                    "failed passive transition could not restore blocked authority"
                ) from error
            raise

    def _set_failed_passive_blocked(self, action: ControllerAction) -> None:
        self.routing_lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_fd = os.open(self.routing_lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        self._acquire_routing_writer(lock_fd)
        try:
            self._restore_blocked_authority_locked(action)
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)

    def disable_active(self, action: ControllerAction) -> None:
        self._set_mode(action, DataPlaneMode.BLOCKED)

    def _static_configuration_absent(self) -> bool | None:
        if not self.static_tunnel_names:
            return None
        loaded = self._run(*ipsec_observation.command(), "--configuration")
        if loaded.returncode:
            return None
        try:
            inventory = ipsec_observation.ConfigurationInventory.from_json(loaded.stdout)
            return not inventory.connections.intersection(self.static_tunnel_names)
        except ValueError:
            return None

    def _static_suspension(self, raw_sas: str) -> bool | None:
        from .tunnel_observation import scoped_ike_ids

        configuration_absent = self._static_configuration_absent()
        if configuration_absent is not True:
            return configuration_absent
        try:
            return not scoped_ike_ids(raw_sas, set(self.static_tunnel_names or ()))
        except ValueError:
            return None

    def _suspend_passive_tunnels(self, action: ControllerAction) -> None:
        self.routing_lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_fd = os.open(self.routing_lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        self._acquire_routing_writer(lock_fd)
        try:
            if self._forwarding() or self.mode() is not DataPlaneMode.PASSIVE:
                raise RuntimeError("cold static standby lost its passive forwarding fence")
            from .tunnel_observation import scoped_ike_ids

            # Materialization must have removed responder and initiation authority
            # before terminating any SA. Never unload unrelated BGP connections.
            if self._static_configuration_absent() is not True:
                raise RuntimeError("static standby loaded authority is unproven")
            listed = self._run(*ipsec_observation.command())
            if listed.returncode:
                raise RuntimeError("static standby SA state unavailable")
            names = set(self.static_tunnel_names or ())
            for uniqueid in scoped_ike_ids(listed.stdout, names):
                result = self._run(
                    self.commands.swanctl, "--terminate", "--ike-id", uniqueid, "--timeout", "1"
                )
                if result.returncode:
                    raise RuntimeError("static standby suspension failed")
            listed = self._run(*ipsec_observation.command())
            if listed.returncode or self._static_suspension(listed.stdout) is not True:
                raise RuntimeError("static standby suspension is incomplete")
            if self.inactive_static_reconciler is not None:
                self.inactive_static_reconciler(action, False)
            self._write_state(action, DataPlaneMode.PASSIVE)
            self._write_guard(action, DataPlaneMode.PASSIVE)
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)

    def prepare_candidate(self, action: ControllerAction) -> None:
        if not self.tunnel_cold_passive:
            raise RuntimeError("candidate tunnel preparation is not enabled for this runtime")
        self.routing_lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_fd = os.open(self.routing_lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        self._acquire_routing_writer(lock_fd)
        try:
            if self._forwarding() or self.mode() is not DataPlaneMode.PASSIVE:
                raise RuntimeError("candidate tunnel preparation requires passive fenced mode")
            # Kernel protection is lost when a cold standby reboots. Route
            # reconciliation precedes enable_active and requires this proof,
            # so restore it here while the forwarding fence is still closed.
            if self.destination_protection is not None:
                self.destination_protection.install()
            if self.candidate_preparer is not None:
                self.candidate_preparer()
            load = self._run(self.commands.swanctl, "--load-all", "--noprompt")
            if load.returncode != 0:
                raise RuntimeError("candidate tunnel configuration could not be loaded")
            if self.inactive_static_reconciler is not None:
                self.inactive_static_reconciler(action, True)
            from .tunnel_observation import scoped_ike_ids

            for attempt in range(1, self.passive_materialization_attempts + 1):
                listed = self._run(*ipsec_observation.command())
                if listed.returncode == 0 and self.static_tunnel_names:
                    identities = set(scoped_ike_ids(listed.stdout, set(self.static_tunnel_names)))
                    if any(
                        str(sa["uniqueid"]) in identities and sa.get("state") == "ESTABLISHED"
                        for _, sa in ipsec_observation.parse_sas(listed.stdout)
                    ):
                        break
                if attempt < self.passive_materialization_attempts:
                    self._effect_sleep(self.passive_materialization_interval)
            else:
                raise RuntimeError("candidate IKE SA establishment did not converge")
            if self._forwarding():
                raise RuntimeError("candidate tunnel preparation changed forwarding state")
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)

    def origination_policy_ready(self) -> bool:
        """Prove the installed policy without requiring remote convergence."""
        return bool(self.origination_verifier is not None and self.origination_verifier())

    def prepare_owner_origination(
        self, action: ControllerAction, revalidate: Callable[[], None]
    ) -> None:
        """Permit the exact owner's local prefixes while forwarding remains fenced."""
        self.routing_lock_path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(self.routing_lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        self._acquire_routing_writer(descriptor)
        try:
            try:
                revalidate()
                if self._forwarding() or self.mode() not in {
                    DataPlaneMode.PASSIVE,
                    DataPlaneMode.ORIGINATING,
                }:
                    raise RuntimeError("owner origination requires a fenced prepared data plane")
                if self.destination_protection is None:
                    raise RuntimeError("owner origination requires destination protection")
                self.destination_protection.install()
                if self.candidate_preparer is not None:
                    self.candidate_preparer()
                if self._run(self.commands.swanctl, "--load-all", "--noprompt").returncode:
                    raise RuntimeError("owner origination IPsec configuration load failed")
                if self.inactive_static_reconciler is not None:
                    self.inactive_static_reconciler(action, True)
                revalidate()
                if self.active_preparer is None:
                    raise RuntimeError("owner origination preparation is unavailable")
                self.active_preparer()
                if self._forwarding() or not self.origination_policy_ready():
                    raise RuntimeError("owner origination policy or forwarding fence is unproven")
                self.destination_protection.verify()
                revalidate()
                self._write_state(action, DataPlaneMode.ORIGINATING)
                self._write_guard(action, DataPlaneMode.ORIGINATING)
            except Exception:
                self._restore_blocked_authority_locked(action)
                raise
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)

    def emergency_fence(
        self, action: ControllerAction, *, verification_timeout: float = 0.2
    ) -> None:
        """Physically disable forwarding without waiting for the ordinary routing lock."""

        result = self.runner(
            (self.commands.sysctl, "-w", "net.ipv4.ip_forward=0"),
            min(self.command_timeout, 0.75),
        )
        verified = self.runner(
            (self.commands.sysctl, "-n", "net.ipv4.ip_forward"),
            min(self.command_timeout, verification_timeout),
        )
        if result.returncode != 0 or verified.returncode != 0 or verified.stdout.strip() != "0":
            raise RuntimeError("emergency local forwarding fence was not verified")
        # Forwarding is already physically closed. Persistence is deliberately
        # last so a filesystem or lock failure cannot delay the safety action.
        self._write_state(action, DataPlaneMode.BLOCKED)
        self._write_guard(action, DataPlaneMode.BLOCKED)

    def repair_local(self, action: ControllerAction) -> RepairDisposition:
        if action.repair_deadline_at is None or not action.repair_reasons:
            raise RuntimeError("local repair action has no bounded authority")
        reload_missing = "daemon-configuration-missing:strongswan" in action.repair_reasons
        components = tuple(
            dict.fromkeys(
                [
                    reason.split(":", 1)[1]
                    for reason in action.repair_reasons
                    if reason.startswith("daemon-failed:")
                ]
                + (["strongswan"] if reload_missing else [])
            )
        )
        if not components or any(c not in {"strongswan", "frr"} for c in components):
            raise RuntimeError("local repair lacks a confirmed component defect")
        if action.repair_mode is DataPlaneMode.PASSIVE and (
            not reload_missing or components != ("strongswan",)
        ):
            raise RuntimeError("passive repair permits only missing-configuration reload")
        repair_deadline = action.repair_deadline_at - 1.0
        from ..local_commands import CURRENT

        inherited = CURRENT.get()
        if inherited is not None:
            repair_deadline = min(repair_deadline, inherited.deadline)
        descriptor = None
        attempted = False
        try:
            # Expiry retains the existing emergency fence, without waiting for a writer.
            if self.monotonic_clock() >= repair_deadline:
                raise TimeoutError("local repair deadline expired")
            if "strongswan" in components:
                self.routing_lock_path.parent.mkdir(parents=True, exist_ok=True)
                descriptor = os.open(self.routing_lock_path, os.O_CREAT | os.O_RDWR, 0o600)
                try:
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    return RepairDisposition.ATTEMPTED if attempted else RepairDisposition.DEFERRED
            for component in components:
                status = self._run_before(
                    repair_deadline,
                    self.commands.systemctl,
                    "show",
                    component,
                    "--property=ActiveState",
                    "--value",
                )
                missing_only = component == "strongswan" and reload_missing
                if status.returncode or status.stdout.strip() != (
                    "active" if missing_only else "failed"
                ):
                    return RepairDisposition.ATTEMPTED if attempted else RepairDisposition.DEFERRED
                if component == "strongswan":
                    try:
                        if self.mode() is not action.repair_mode:
                            return (
                                RepairDisposition.ATTEMPTED
                                if attempted
                                else RepairDisposition.DEFERRED
                            )
                        if action.repair_mode is DataPlaneMode.PASSIVE:
                            guard = json.loads(self.guard_path.read_text(encoding="utf-8"))
                            if not (
                                isinstance(guard, dict)
                                and guard.get("guard_boot_id") == action.boot_id
                                and guard.get("data_plane_mode") == DataPlaneMode.PASSIVE.value
                                and not self._forwarding()
                            ):
                                return (
                                    RepairDisposition.ATTEMPTED
                                    if attempted
                                    else RepairDisposition.DEFERRED
                                )
                        if missing_only:
                            if not self._missing_ipsec_configuration(deadline=repair_deadline):
                                return (
                                    RepairDisposition.ATTEMPTED
                                    if attempted
                                    else RepairDisposition.DEFERRED
                                )
                        elif self.ipsec_configuration_provider is not None:
                            if self.ipsec_configuration_provider() is None:
                                return (
                                    RepairDisposition.ATTEMPTED
                                    if attempted
                                    else RepairDisposition.DEFERRED
                                )
                        else:
                            return (
                                RepairDisposition.ATTEMPTED
                                if attempted
                                else RepairDisposition.DEFERRED
                            )
                    except (OSError, ValueError, RuntimeError):
                        if self.monotonic_clock() >= repair_deadline:
                            raise TimeoutError("local repair proof exceeded its deadline") from None
                        return (
                            RepairDisposition.ATTEMPTED if attempted else RepairDisposition.DEFERRED
                        )
                attempted = True
                if not missing_only:
                    result = self._run_before(
                        repair_deadline, self.commands.systemctl, "restart", component
                    )
                    if result.returncode:
                        raise RuntimeError("component repair did not complete")
                if component == "strongswan":
                    if self.ipsec_reload_preparer is None:
                        raise RuntimeError("component kernel recovery is unavailable")
                    try:
                        self.ipsec_reload_preparer(action, repair_deadline)
                    except (OSError, ValueError, TypeError):
                        raise RuntimeError(
                            "component kernel recovery evidence is unavailable"
                        ) from None
                    loaded = self._run_before(
                        repair_deadline, self.commands.swanctl, "--load-all", "--noprompt"
                    )
                    if loaded.returncode:
                        raise RuntimeError("component configuration did not reload")
        except (RuntimeError, TimeoutError):
            if self._passive_repair_fenced(action):
                # Retain the consumed passive attempt. Returning to BLOCKED
                # would re-enter initial materialization and renew the loader.
                return RepairDisposition.ATTEMPTED
            self.emergency_fence(
                action,
                verification_timeout=0.1 if action.repair_mode is DataPlaneMode.PASSIVE else 0.2,
            )
        finally:
            if descriptor is not None:
                os.close(descriptor)
        return RepairDisposition.ATTEMPTED

    def _passive_repair_fenced(self, action: ControllerAction) -> bool:
        """Spend only the reserved fence time after the repair budget expires."""
        if action.repair_mode is not DataPlaneMode.PASSIVE:
            return False
        try:
            state = json.loads(self.state_path.read_text())
            guard = json.loads(self.guard_path.read_text())
            if not (
                isinstance(state, dict)
                and state.get("schema") == "nebius-vpngw/vm-ha-data-plane-v1"
                and state.get("mode") == DataPlaneMode.PASSIVE.value
                and state.get("boot_id") == action.boot_id
                and isinstance(guard, dict)
                and guard.get("guard_boot_id") == action.boot_id
                and guard.get("data_plane_mode") == DataPlaneMode.PASSIVE.value
            ):
                return False
            observed = self.runner(
                (self.commands.sysctl, "-n", "net.ipv4.ip_forward"),
                min(self.command_timeout, 0.1),
            )
            return observed.returncode == 0 and observed.stdout.strip() == "0"
        except (OSError, ValueError, subprocess.SubprocessError, TimeoutError):
            return False

    def enable_active(self, action: ControllerAction) -> None:
        # Promotion prerequisites must be installed and verified while the
        # forwarding fence is still closed.  A failed preparation therefore
        # cannot expose an incompletely protected gateway.
        self.routing_lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_fd = os.open(self.routing_lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        self._acquire_routing_writer(lock_fd)
        try:
            try:
                if self.destination_protection is not None:
                    self.destination_protection.install()
            except Exception:
                self._restore_blocked_authority_locked(action)
                raise
            if self._forwarding():
                if self.mode() is not DataPlaneMode.ACTIVE:
                    raise RuntimeError("forwarding is enabled without active authority")
                try:
                    self._require_bgp_exports(DataPlaneMode.ACTIVE)
                except Exception as error:
                    self._restore_blocked_authority_locked(action)
                    raise RuntimeError(
                        "replayed active authority did not retain exact BGP exports"
                    ) from error
                return
            try:
                if self.active_preparer is not None:
                    self.active_preparer()
                if self._forwarding():
                    raise RuntimeError("active preparation changed forwarding state")
                if self.inactive_static_reconciler is not None:
                    self.inactive_static_reconciler(action, True)
                self._require_bgp_exports(DataPlaneMode.ACTIVE)
                if self._forwarding():
                    raise RuntimeError("active export verification changed forwarding state")
                self._set_mode_locked(action, DataPlaneMode.ACTIVE)
            except Exception as error:
                try:
                    self._restore_blocked_authority_locked(action)
                except Exception:
                    raise RuntimeError(
                        "failed active transition could not restore blocked authority"
                    ) from error
                raise
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)

    def request_agent_reconcile(self) -> None:
        reload_agent = self._run(
            self.commands.systemctl,
            "reload-or-restart",
            "nebius-vpngw-agent",
        )
        if reload_agent.returncode != 0:
            raise RuntimeError("active data-plane reconciliation could not be requested")

    def mode(self) -> DataPlaneMode:
        forwarding = self._forwarding()
        if not self.state_path.exists():
            if forwarding:
                raise RuntimeError("forwarding is enabled without durable VM-HA authority")
            return DataPlaneMode.BLOCKED
        try:
            value = json.loads(self.state_path.read_text(encoding="utf-8"))
            if not isinstance(value, Mapping) or value.get("schema") != (
                "nebius-vpngw/vm-ha-data-plane-v1"
            ):
                raise ValueError
            mode = DataPlaneMode(str(value.get("mode")))
            if forwarding != (mode is DataPlaneMode.ACTIVE):
                raise ValueError
            return mode
        except (OSError, ValueError, json.JSONDecodeError):
            if forwarding:
                raise RuntimeError("forwarding conflicts with durable VM-HA authority") from None
            return DataPlaneMode.BLOCKED


class RouteBackend(Protocol):
    def verify_target(self, target: VMHARouteTarget) -> None: ...

    def verify_migration_route(self, binding: VMHAMigrationRouteBinding) -> bool: ...

    def verify_migration_successor(
        self,
        binding: VMHAMigrationRouteBinding,
        ownership: ManagedRouteOwnership,
    ) -> bool: ...

    def list_routes(
        self, target: VMHARouteTarget, ownership: Mapping[str, ManagedRouteOwnership]
    ) -> tuple[ManagedRouteSnapshot | RouteOccupancySnapshot, ...]: ...

    def apply_mutation(self, mutation: RouteMutation) -> str | None: ...

    def recover_deleted_route(self, mutation: RouteMutation) -> bool: ...

    def recover_created_route(self, mutation: RouteMutation) -> str | None: ...

    def recover_restored_route(self, mutation: RouteMutation) -> str | None: ...


class RuntimeStateStore:
    """Small atomic store for route ledger, transition, and exact receipt state."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.ledger_path = root / "route-ledger.json"
        self.transition_path = root / "route-transition.json"
        self.receipt_path = root / "route-receipt.json"
        self.pending_path = root / "route-pending.json"
        self.admission: Callable[[], str] | None = None

    @staticmethod
    def _read(path: Path) -> Mapping[str, object] | None:
        if not path.exists():
            return None
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, Mapping):
            raise ValueError("VM-HA runtime state is malformed")
        return value

    def load_ledger(self) -> dict[str, ManagedRouteOwnership]:
        value = self._read(self.ledger_path)
        if value is None:
            return {}
        if value.get("schema") != "nebius-vpngw/vm-ha-route-ledger-v1":
            raise ValueError("VM-HA route ledger schema is invalid")
        routes = value.get("routes")
        if not isinstance(routes, Mapping):
            raise ValueError("VM-HA route ledger is malformed")
        result: dict[str, ManagedRouteOwnership] = {}
        for route_id, record in routes.items():
            if not isinstance(route_id, str) or not isinstance(record, Mapping):
                raise ValueError("VM-HA route ledger entry is malformed")
            result[route_id] = ManagedRouteOwnership(
                cluster_id=str(record.get("cluster_id") or ""),
                kind=ManagedRouteKind(str(record.get("kind"))),
                route_target=VMHARouteTarget.model_validate(record.get("route_target")),
            )
        return result

    def save_ledger(self, ledger: Mapping[str, ManagedRouteOwnership]) -> None:
        _atomic_write_json(
            self.ledger_path,
            {
                "routes": {
                    route_id: {
                        "cluster_id": owner.cluster_id,
                        "kind": owner.kind.value,
                        "route_target": owner.route_target.model_dump(mode="json"),
                    }
                    for route_id, owner in sorted(ledger.items())
                },
                "schema": "nebius-vpngw/vm-ha-route-ledger-v1",
            },
        )

    def load_transition(self, *, now: float) -> RouteTransitionState:
        value = self._read(self.transition_path)
        if value is None:
            return RouteTransitionState(now)
        if value.get("schema") != "nebius-vpngw/vm-ha-route-transition-v1":
            raise ValueError("VM-HA route transition schema is invalid")
        counts = value.get("absent_bgp_observations")
        takeover_started_at = value.get("takeover_started_at")
        if (
            not isinstance(counts, list)
            or isinstance(takeover_started_at, bool)
            or not isinstance(takeover_started_at, (int, float))
            or not math.isfinite(takeover_started_at)
        ):
            raise ValueError("VM-HA route transition counts are invalid")
        return RouteTransitionState(
            takeover_started_at=float(takeover_started_at),
            absent_bgp_observations=tuple((str(item[0]), int(item[1])) for item in counts),
        )

    def save_transition(self, state: RouteTransitionState) -> None:
        _atomic_write_json(
            self.transition_path,
            {
                "absent_bgp_observations": [list(item) for item in state.absent_bgp_observations],
                "schema": "nebius-vpngw/vm-ha-route-transition-v1",
                "takeover_started_at": state.takeover_started_at,
            },
        )

    def save_route_reconciliation_receipt(self, receipt: Mapping[str, object]) -> None:
        _atomic_write_json(self.receipt_path, receipt)

    def load_route_reconciliation_receipt(self) -> Mapping[str, object] | None:
        return self._read(self.receipt_path)

    def save_pending_mutation(
        self, mutation: RouteMutation, context: RouteReconciliationContext
    ) -> None:
        if mutation.kind is RouteMutationKind.REPLACE and mutation.rollback is None:
            raise ValueError("VM-HA replacement intent requires an exact rollback snapshot")
        pending = PendingRouteMutation(mutation=mutation, context=context)
        existing = self.load_pending_mutation()
        if existing is not None:
            if existing == pending:
                return
            raise ValueError("another VM-HA route mutation intent is pending")
        if self.admission is not None:
            from ...routing_semantics import pending_admission

            pending_admission(self, mutation, context, self.admission(), publish=True)
        self._write_pending_mutation(pending)

    @staticmethod
    def _mutation_payload(mutation: RouteMutation) -> dict[str, object]:
        return {
            "allocation_id": mutation.allocation_id,
            "cluster_id": mutation.cluster_id,
            "kind": mutation.kind.value,
            "prefix": mutation.prefix,
            "route_id": mutation.route_id,
            "route_kind": mutation.route_kind.value,
            "route_target": mutation.route_target.model_dump(mode="json"),
        }

    def _write_pending_mutation(self, pending: PendingRouteMutation) -> None:
        if pending.record_version != 2:
            raise ValueError("VM-HA legacy route intent cannot be rewritten implicitly")
        accepted = pending.accepted_operation
        _atomic_write_json(
            self.pending_path,
            {
                "accepted_operation": (
                    None
                    if accepted is None
                    else {
                        "action": accepted.action,
                        "action_operation_id": accepted.action_operation_id,
                        "cloud_operation_id": accepted.cloud_operation_id,
                    }
                ),
                "context": pending.context.to_dict(),
                "mutation": self._mutation_payload(pending.mutation),
                "phase": pending.phase.value,
                "rollback": (
                    None
                    if pending.mutation.rollback is None
                    else pending.mutation.rollback.to_dict()
                ),
                "schema": "nebius-vpngw/vm-ha-route-mutation-intent-v2",
            },
        )

    def load_pending_mutation(
        self,
    ) -> PendingRouteMutation | None:
        value = self._read(self.pending_path)
        if value is None:
            return None
        schema = value.get("schema")
        if schema == "nebius-vpngw/vm-ha-route-mutation-intent-v1":
            if set(value) != {"context", "mutation", "schema"}:
                raise ValueError("VM-HA route mutation intent is malformed")
            phase = RouteMutationPhase.INTENT
            rollback = None
            accepted = None
            record_version = 1
        elif schema == "nebius-vpngw/vm-ha-route-mutation-intent-v2":
            if set(value) != {
                "accepted_operation",
                "context",
                "mutation",
                "phase",
                "rollback",
                "schema",
            }:
                raise ValueError("VM-HA route mutation intent is malformed")
            try:
                phase = RouteMutationPhase(str(value.get("phase")))
            except ValueError as error:
                raise ValueError("VM-HA route mutation phase is invalid") from error
            raw_rollback = value.get("rollback")
            rollback = (
                None if raw_rollback is None else RouteRollbackSnapshot.from_mapping(raw_rollback)
            )
            raw_accepted = value.get("accepted_operation")
            if raw_accepted is None:
                accepted = None
            elif isinstance(raw_accepted, Mapping) and set(raw_accepted) == {
                "action",
                "action_operation_id",
                "cloud_operation_id",
            }:
                accepted = AcceptedRouteOperation(
                    action_operation_id=str(raw_accepted["action_operation_id"]),
                    action=str(raw_accepted["action"]),
                    cloud_operation_id=str(raw_accepted["cloud_operation_id"]),
                )
            else:
                raise ValueError("VM-HA accepted route operation is malformed")
            record_version = 2
        else:
            raise ValueError("VM-HA route mutation intent is malformed")
        mutation = value.get("mutation")
        if not isinstance(mutation, Mapping) or set(mutation) != {
            "allocation_id",
            "cluster_id",
            "kind",
            "prefix",
            "route_id",
            "route_kind",
            "route_target",
        }:
            raise ValueError("VM-HA route mutation intent is malformed")
        route_id = mutation["route_id"]
        if route_id is not None and not isinstance(route_id, str):
            raise ValueError("VM-HA route mutation intent route identity is invalid")
        route_mutation = RouteMutation(
            kind=RouteMutationKind(str(mutation["kind"])),
            prefix=str(mutation["prefix"]),
            route_kind=ManagedRouteKind(str(mutation["route_kind"])),
            allocation_id=str(mutation["allocation_id"]),
            cluster_id=str(mutation["cluster_id"]),
            route_target=VMHARouteTarget.model_validate(mutation["route_target"]),
            route_id=route_id,
            rollback=rollback,
        )
        return PendingRouteMutation(
            mutation=route_mutation,
            context=RouteReconciliationContext.from_mapping(value["context"]),
            phase=phase,
            accepted_operation=accepted,
            record_version=record_version,
        )

    def checkpoint_pending_mutation(
        self,
        expected: PendingRouteMutation,
        *,
        phase: RouteMutationPhase,
        rollback: RouteRollbackSnapshot | None,
        accepted_operation: AcceptedRouteOperation | None,
    ) -> PendingRouteMutation:
        current = self.load_pending_mutation()
        if current != expected:
            raise ValueError("VM-HA route mutation checkpoint changed")
        mutation = replace(current.mutation, rollback=rollback)
        successor = PendingRouteMutation(
            mutation=mutation,
            context=current.context,
            phase=phase,
            accepted_operation=accepted_operation,
            record_version=2,
        )
        self._write_pending_mutation(successor)
        observed = self.load_pending_mutation()
        if observed != successor:
            raise RuntimeError("VM-HA route mutation checkpoint did not reread exactly")
        return successor

    def clear_pending_mutation(self, expected: PendingRouteMutation) -> None:
        if self.load_pending_mutation() != expected:
            raise ValueError("VM-HA route mutation intent changed before clearing")
        self.pending_path.unlink()
        directory = os.open(self.pending_path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


class BoundRouteRuntime:
    def __init__(
        self,
        *,
        binding: VMHARuntimeBinding,
        local_node_id: str,
        cloud: BoundCloudRuntime,
        data_plane: LocalDataPlanePort,
        backend: RouteBackend,
        store: RuntimeStateStore,
        static_manifest_json: str,
        bgp_policy_json: str,
        expected_import_policy_digest: str,
        clock: Callable[[], float] = time.time,
        takeover_hold_down_seconds: float = 30.0,
        withdrawal_stability_observations: int = 3,
        admission: Callable[[], str] | None = None,
    ) -> None:
        if hashlib.sha256(bgp_policy_json.encode()).hexdigest() != binding.bgp_policy_digest:
            raise ValueError("Committed BGP policy manifest digest mismatch")
        self.binding = binding
        self.local_node_id = local_node_id
        self.cloud = cloud
        self.data_plane = data_plane
        self.backend = backend
        self.store = store
        self.admission = admission
        self.store.admission = admission
        if admission is not None:
            self.backend.admit_effect = self._admit_effect  # type: ignore[attr-defined]
        bind_route_authority = getattr(self.backend, "bind_route_authority", None)
        if callable(bind_route_authority):
            bind_route_authority(
                cluster_id=binding.cluster_id,
                allocation_id=binding.shared_allocation_id,
                route_targets=binding.route_targets,
            )
        bind_migration_routes = getattr(self.backend, "bind_migration_routes", None)
        if callable(bind_migration_routes):
            bind_migration_routes(binding.migration_routes)
        set_checkpoint = getattr(self.backend, "set_mutation_checkpoint", None)
        if callable(set_checkpoint):
            set_checkpoint(self.store)
        self.static_manifest = LogicalStaticRouteManifest.from_committed_json(
            static_manifest_json, expected_digest=binding.static_routes_digest
        )
        # Source-selected destinations still require Static tunnel preparation
        # and native readiness, although they are excluded from ordinary cloud
        # route publication. Keep those two obligations separate.
        self.static_required_prefixes = self.static_manifest.prefixes | frozenset(
            prefix
            for record in json.loads(static_manifest_json)
            for prefix in (record.get("enforced_routing") or {}).get("destinations", ())
        )
        self.bgp_policies = json.loads(bgp_policy_json)
        if not isinstance(self.bgp_policies, list):
            raise ValueError("Committed BGP policy manifest must be a list")
        declarations = {
            record["connection"]: record["enforced_routing"]
            for record in [*json.loads(static_manifest_json), *self.bgp_policies]
            if record.get("enforced_routing")
        }
        if set(declarations) != set(binding.enforced_sources):
            raise ValueError("Committed enforced routing lacks exact source-subnet bindings")
        self.enforced_by_subnet: dict[str, frozenset[str]] = {}
        for connection, block in declarations.items():
            for subnet in binding.enforced_sources[connection]:
                self.enforced_by_subnet[subnet] = self.enforced_by_subnet.get(
                    subnet, frozenset()
                ) | frozenset(block["destinations"])
        self.expected_import_policy_digest = expected_import_policy_digest
        self.clock = clock
        self.static_readiness_provider: Callable[[], bool] | None = None
        self.bgp_override_readiness_provider: Callable[[], bool] | None = None
        self.passive_bgp_policy_provider: Callable[[], bool | None] | None = None
        self._route_refresh_required = False
        self.reconciler = VMHARouteReconciler(
            cluster_id=binding.cluster_id,
            node_id=local_node_id,
            takeover_hold_down_seconds=takeover_hold_down_seconds,
            withdrawal_stability_observations=withdrawal_stability_observations,
            route_targets=binding.route_targets,
            enforced_by_subnet=self.enforced_by_subnet,
            ordinary_shared=frozenset(
                p for record in self.bgp_policies for p in record.get("ordinary_shared", ())
            ),
        )

    def _admit_effect(self) -> str | None:
        if self.admission is None:
            return None
        from ...routing_semantics import pending_admission

        admission = self.admission()
        pending = self.store.load_pending_mutation()
        if pending is not None:
            pending_admission(self.store, pending.mutation, pending.context, admission)
        return admission

    def _bgp(self, observed: LocalDataPlaneObservation) -> BGPRouteReadiness:
        if not self.bgp_policies:
            return BGPRouteReadiness.normalize(
                configured_sessions=("not-required",),
                established_sessions=("not-required",),
                required_prefixes=(),
                learned_prefixes=(),
                usable_xfrm_prefixes=(),
                observed_import_policy_digest=observed.observed_bgp_policy_digest,
                committed_import_policy_digest=self.expected_import_policy_digest,
            )
        required: set[str] = set()
        for policy in self.bgp_policies:
            if not isinstance(policy, Mapping) or not isinstance(
                policy.get("remote_prefixes"), list
            ):
                raise ValueError("Committed BGP policy record is invalid")
            required.update(str(prefix) for prefix in policy["remote_prefixes"])
            enforced = policy.get("enforced_routing")
            if enforced is not None:
                required.update(str(prefix) for prefix in enforced["destinations"])
        return BGPRouteReadiness.normalize(
            configured_sessions=observed.configured_bgp_sessions,
            established_sessions=observed.established_bgp_sessions,
            required_prefixes=required,
            learned_prefixes=observed.learned_bgp_prefixes,
            usable_xfrm_prefixes=observed.usable_xfrm_prefixes,
            observed_import_policy_digest=observed.observed_bgp_policy_digest,
            committed_import_policy_digest=self.expected_import_policy_digest,
        )

    def readiness(self, *, strict: bool = False) -> LocalReadiness:
        protection = getattr(self.data_plane, "destination_protection", None)
        protection_ready = protection is not None and protection.ready()
        try:
            observed = self.data_plane.observe()
        except RuntimeError:
            if strict:
                raise
            # A freshly guarded member intentionally starts before FRR and
            # strongSwan are materialized.  Treat unavailable local service
            # observations as not-ready so the controller can enter passive
            # and request that materialization.  Promotion remains blocked
            # until a later complete observation proves every readiness bit.
            return LocalReadiness(
                bool(getattr(self.data_plane, "confirmed_services", False)),
                False,
                False,
                False,
                sample_complete=False,
                protection_ready=protection_ready,
            )
        bgp = self._bgp(observed)
        static_ready = self.static_required_prefixes.issubset(observed.usable_xfrm_prefixes)
        if self.static_readiness_provider is not None:
            static_ready = static_ready and self.static_readiness_provider()
        required_xfrm_prefixes = self.static_required_prefixes | bgp.required_prefixes
        protection = getattr(self.data_plane, "destination_protection", None)
        if protection is not None:
            # Withdrawal retains plaintext-drop intent without retaining a route
            # obligation. Explicit requirements above remain unconditional.
            required_xfrm_prefixes |= (
                frozenset(protection._destinations(protection._ledger())) & bgp.learned_prefixes
            )
        missing_redundant_sessions = (
            bgp.configured_sessions - bgp.established_sessions
            if bgp.promotion_ready
            else frozenset()
        )
        export_ready = observed.bgp_export_state is BGPExportState.MATCH
        mode = self.data_plane.mode()
        passive_policy = (
            self.passive_bgp_policy_provider()
            if self.passive_bgp_policy_provider is not None and mode is DataPlaneMode.PASSIVE
            else True
        )
        override_ready = (
            self.bgp_override_readiness_provider is None or self.bgp_override_readiness_provider()
        )
        export_reason = {
            BGPExportState.DRIFT: "bgp-export-drift",
            BGPExportState.UNKNOWN: "bgp-export-unavailable",
        }.get(observed.bgp_export_state)
        passive_mode = mode is DataPlaneMode.PASSIVE
        routing_hygiene_ready = observed.routing_hygiene_ready
        hygiene_reason = "routing-hygiene-not-ready" if not routing_hygiene_ready else None
        verifier = getattr(self.data_plane, "origination_policy_ready", None)
        readiness = LocalReadiness(
            diagnostic_reasons=bgp.blocked_reasons,
            # Missing/ambiguous installed import-policy evidence is unknown,
            # not permission to start the owner origination phase.
            sample_complete=passive_policy is not None,
            origination_required=bool(self.bgp_policies),
            origination_ready=bool(
                mode is DataPlaneMode.ORIGINATING and callable(verifier) and verifier()
            ),
            service_healthy=observed.service_healthy,
            protection_ready=protection_ready,
            local_defects=tuple("daemon-failed:" + name for name in observed.failed_services)
            + (
                ("daemon-configuration-missing:strongswan",)
                if observed.ipsec_configuration_missing
                else ()
            ),
            required_destinations=tuple(sorted(required_xfrm_prefixes)),
            covered_destinations=tuple(
                sorted(
                    prefix
                    for prefix in required_xfrm_prefixes
                    if covers(observed.usable_xfrm_prefixes, frozenset({prefix}))
                )
            ),
            static_ready=static_ready,
            bgp_ready=bgp.promotion_ready
            and export_ready
            and override_ready
            and passive_policy is True,
            xfrm_ready=static_ready
            and required_xfrm_prefixes.issubset(observed.usable_xfrm_prefixes),
            path_degraded=bool(
                missing_redundant_sessions or export_reason or hygiene_reason or not override_ready
            ),
            degraded_reasons=tuple(
                reason
                for condition, reason in (
                    (
                        bool(missing_redundant_sessions),
                        "redundant-bgp-session-unavailable",
                    ),
                    (export_reason is not None, export_reason or ""),
                    (not override_ready, "bgp-override-coverage-unavailable"),
                    (hygiene_reason is not None, hygiene_reason or ""),
                )
                if condition
            ),
            routing_hygiene_ready=routing_hygiene_ready,
            passive_policy_refresh_required=passive_policy is False
            and override_ready
            and export_ready,
        )
        candidate_preparation_required = bool(
            self.static_required_prefixes and passive_mode and not readiness.static_ready
        )
        cold_standby_ready = bool(
            candidate_preparation_required
            and observed.service_healthy
            and readiness.bgp_ready
            and observed.static_suspended is True
            and not (self.static_required_prefixes & observed.usable_xfrm_prefixes)
            and routing_hygiene_ready
        )
        return replace(
            readiness,
            candidate_preparation_required=candidate_preparation_required,
            cold_standby_ready=cold_standby_ready,
        )

    def _current_ownership(
        self, *, require_takeover_fence: bool
    ) -> VerifiedAllocationOwnership | None:
        observed = self.cloud.observe()
        exact_local = observed.local_attachment_exact(self.local_node_id)
        fenced = observed.transfer_complete(self.local_node_id)
        if not exact_local or (require_takeover_fence and not fenced):
            return None
        return VerifiedAllocationOwnership(
            cluster_id=self.binding.cluster_id,
            candidate_node_id=self.local_node_id,
            observed_owner_node_id=self.local_node_id,
            allocation_id=observed.allocation_id,
            ownership_epoch=observed.ownership_epoch,
        )

    def _ownership(self, *, require_takeover_fence: bool) -> VerifiedAllocationOwnership:
        ownership = self._current_ownership(require_takeover_fence=require_takeover_fence)
        if ownership is None:
            raise RuntimeError("route reconciliation requires exact current ownership authority")
        return ownership

    def _routes(self, ledger: Mapping[str, ManagedRouteOwnership]):
        routes: list[ManagedRouteSnapshot | RouteOccupancySnapshot] = []
        for target in self.binding.route_targets:
            self.backend.verify_target(target)
            routes.extend(self.backend.list_routes(target, ledger))
        return tuple(routes)

    def _adopt_migration_routes(
        self,
        ledger: dict[str, ManagedRouteOwnership],
        bgp: BGPRouteReadiness,
    ) -> None:
        """Seed exact approval-bound authority after current owner/cloud reproof."""

        desired_kinds = {prefix: ManagedRouteKind.BGP for prefix in bgp.eligible_prefixes}
        desired_kinds.update(
            {prefix: ManagedRouteKind.STATIC for prefix in self.static_manifest.prefixes}
        )
        changed = False
        for migration in self.binding.migration_routes:
            route_kind = (
                ManagedRouteKind.ENFORCED
                if migration.prefix
                in self.enforced_by_subnet.get(migration.route_target.workload_subnet_id, ())
                else desired_kinds.get(migration.prefix)
            )
            if route_kind is None:
                continue
            expected = ManagedRouteOwnership(
                cluster_id=self.binding.cluster_id,
                kind=route_kind,
                route_target=migration.route_target,
            )
            recorded = ledger.get(migration.route_id)
            if recorded is not None:
                if (
                    recorded.cluster_id != expected.cluster_id
                    or recorded.route_target != expected.route_target
                ):
                    raise RuntimeError(
                        "approval-bound migration route conflicts with the durable ledger"
                    )
                if self.backend.verify_migration_successor(migration, expected):
                    if recorded.kind is not expected.kind:
                        ledger[migration.route_id] = expected
                        changed = True
                    continue
                if recorded.kind is not expected.kind and self.backend.verify_migration_successor(
                    migration, recorded
                ):
                    # Existing HA cloud labels still prove the old kind. Keep
                    # that authority until the normal replacement transaction
                    # publishes and verifies its successor; eagerly retyping the
                    # ledger would make every subsequent cloud read conflict.
                    continue
                if not self.backend.verify_migration_route(migration):
                    raise RuntimeError("approval-bound migration route changed before replacement")
                if recorded.kind is not expected.kind:
                    # Route kind is controller-owned intent, not cloud identity. A
                    # generation may deliberately make one exact owned prefix
                    # static instead of BGP (or the reverse).  Retype the durable
                    # record only after current owner/cloud reproof and an exact
                    # approval-bound route verification; foreign cluster/target
                    # records remain non-adoptable above.
                    ledger[migration.route_id] = expected
                    changed = True
                continue
            self.backend.verify_target(migration.route_target)
            routes = self.backend.list_routes(migration.route_target, ledger)
            successor_present = any(
                isinstance(route, ManagedRouteSnapshot)
                and route.prefix == migration.prefix
                and route.ownership == expected
                for route in routes
            )
            if successor_present:
                continue
            if not any(route.route_id == migration.route_id for route in routes):
                # The approved route no longer exists, for example because this
                # owner deleted it after a stable BGP withdrawal. There is
                # nothing to adopt: ordinary planning publishes a fresh owned
                # route, and a foreign route at the prefix still refuses there.
                continue
            if not self.backend.verify_migration_route(migration):
                raise RuntimeError("approval-bound migration route changed before adoption")
            ledger[migration.route_id] = expected
            changed = True
        if changed:
            self.store.save_ledger(ledger)

    def _adopt_cloud_authority_routes(
        self,
        ledger: dict[str, ManagedRouteOwnership],
    ) -> None:
        """Adopt routes whose published cloud authority proves this cluster owns them.

        ``synchronize_authority_labels`` publishes each owned route's authority
        onto the cloud route as a shared two-node ledger, and ``list_routes``
        already merges that cloud authority with the local ledger when planning.
        A member re-promoted after a peer failover never recorded the peer-authored
        successor route in its own durable ledger, so ``_apply_mutation`` — which
        reads the local ledger directly — would otherwise refuse to reconcile it
        ("route mutation lacks exact durable management authority"). Promotion has
        already fenced the former owner (Stopped) and confirmed the shared
        allocation, so persisting the published authority locally is safe; only
        routes whose cloud labels prove this exact cluster's authority are adopted.
        """

        changed = False
        for target in self.binding.route_targets:
            self.backend.verify_target(target)
            for route in self.backend.list_routes(target, ledger):
                if not isinstance(route, ManagedRouteSnapshot):
                    continue
                if route.ownership.cluster_id != self.binding.cluster_id:
                    continue
                if ledger.get(route.route_id) != route.ownership:
                    ledger[route.route_id] = route.ownership
                    changed = True
        if changed:
            self.store.save_ledger(ledger)

    def _retire_stably_absent_ledger_routes(
        self,
        ledger: dict[str, ManagedRouteOwnership],
    ) -> None:
        """Retire only cloud-absent identities after a backend-stable reread."""

        observe_absent = getattr(self.backend, "stably_absent_ledger_route_ids", None)
        if not callable(observe_absent) or not ledger:
            return
        absent = observe_absent(ledger)
        if not isinstance(absent, frozenset) or any(
            not isinstance(route_id, str) or route_id not in ledger for route_id in absent
        ):
            raise RuntimeError("VM-HA absent route-ledger observation is invalid")
        if not absent:
            return
        for route_id in absent:
            del ledger[route_id]
        self.store.save_ledger(ledger)
        if self.store.load_ledger() != ledger:
            raise RuntimeError("VM-HA retired route ledger did not reread exactly")

    def _plan(
        self,
        ownership: VerifiedAllocationOwnership,
        state: RouteTransitionState,
        *,
        prepare_authority: bool = False,
        observed: LocalDataPlaneObservation | None = None,
    ):
        observed = self.data_plane.observe() if observed is None else observed
        bgp = self._bgp(observed)
        ledger = self.store.load_ledger()
        if prepare_authority:
            protection = getattr(self.data_plane, "destination_protection", None)
            if protection is not None:
                existing = self._routes(ledger)
                protection.admit(
                    bgp.eligible_prefixes
                    | frozenset(
                        route.prefix
                        for route in existing
                        if isinstance(route, ManagedRouteSnapshot)
                        and route.ownership.cluster_id == self.binding.cluster_id
                        and route.ownership.kind is ManagedRouteKind.BGP
                    )
                )
            self._retire_stably_absent_ledger_routes(ledger)
            self._adopt_migration_routes(ledger, bgp)
            self._adopt_cloud_authority_routes(ledger)
            synchronize_authority_labels = getattr(
                self.backend,
                "synchronize_authority_labels",
                None,
            )
            if callable(synchronize_authority_labels):
                synchronize_authority_labels(ledger)
        return self.reconciler.plan(
            ownership=ownership,
            static_manifest=self.static_manifest,
            bgp=bgp,
            existing_routes=self._routes(ledger),
            state=state,
            now=self.clock(),
        )

    @staticmethod
    def _context(action: ControllerAction, cluster_id: str) -> RouteReconciliationContext:
        return RouteReconciliationContext(
            operation_id=action.operation_id,
            cluster_id=cluster_id,
            owner_node_id=action.target_node_id,
            allocation_id=action.allocation_id,
            ownership_epoch=action.ownership_epoch,
            generation_id=action.generation_id,
            configuration_digest=action.digests.configuration,
            static_routes_digest=action.digests.static_routes,
            bgp_policy_digest=action.digests.bgp_policy,
            ownership_incarnation=action.ownership_incarnation,
        )

    def _record_compensated_route(
        self,
        mutation: RouteMutation,
        restored_route_id: str,
        ledger: dict[str, ManagedRouteOwnership],
    ) -> None:
        if not mutation.route_id:
            raise RuntimeError("compensated route replacement has no original identity")
        original = ledger.get(mutation.route_id)
        restored = ledger.get(restored_route_id)
        if restored_route_id == mutation.route_id:
            if not self._mutation_predecessor_matches(mutation, original):
                raise RuntimeError("compensated route lacks exact durable management authority")
            return
        if original is None:
            if not self._mutation_predecessor_matches(mutation, restored):
                raise RuntimeError("compensated route ledger recovery is ambiguous")
            return
        if not self._mutation_predecessor_matches(mutation, original) or restored is not None:
            raise RuntimeError("compensated route ledger recovery is ambiguous")
        del ledger[mutation.route_id]
        ledger[restored_route_id] = original
        self.store.save_ledger(ledger)

    def reconcile(self, action: ControllerAction) -> None | RepairDisposition:
        self._admit_effect()
        ownership = self._ownership(require_takeover_fence=action.takeover_fence_required)
        context = self._context(action, self.binding.cluster_id)
        if not context.matches(ownership):
            raise RuntimeError("route action does not match fresh current ownership")
        set_operation_id = getattr(
            self.backend,
            "set_reconciliation_operation_id",
            None,
        )
        if callable(set_operation_id):
            set_operation_id(context.operation_id)
        ledger = self.store.load_ledger()
        pending = self.store.load_pending_mutation()
        if pending is not None:
            pending_mutation = pending.mutation
            pending_context = pending.context
            if not (
                pending_context.has_same_authority(context)
                and pending_mutation.cluster_id == self.binding.cluster_id
                and pending_mutation.allocation_id == self.binding.shared_allocation_id
                and pending_mutation.route_target in self.binding.route_targets
            ):
                raise RuntimeError(
                    "pending route mutation does not match the current controller authority"
                )
            if callable(set_operation_id):
                set_operation_id(pending_context.operation_id)
            if pending.phase is RouteMutationPhase.RESTORED:
                if pending_context.operation_id == context.operation_id:
                    raise RuntimeError("the current route replacement was terminally compensated")
                restored_route_id = self.backend.recover_restored_route(pending_mutation)
                if not restored_route_id:
                    raise RuntimeError(
                        "the compensated route replacement no longer matches cloud truth"
                    )
                self._record_compensated_route(
                    pending_mutation,
                    restored_route_id,
                    ledger,
                )
                self.store.clear_pending_mutation(pending)
                pending = None
            else:
                self._apply_mutation(pending_mutation, ledger)
            if callable(set_operation_id):
                set_operation_id(context.operation_id)

        state = self.store.load_transition(now=self.clock())
        plan = self._plan(ownership, state, prepare_authority=True)
        # Authority preparation can durably adopt an exact migration route.
        # Use that same-cycle ledger for the mutation closure instead of the
        # pre-adoption snapshot loaded before pending-operation recovery.
        ledger = self.store.load_ledger()

        def apply(mutation: RouteMutation) -> None:
            self.store.save_pending_mutation(mutation, context)
            self._apply_mutation(mutation, ledger)

        try:
            result = NebiusSDKRouteBackend.execute_verified_plan(
                plan,
                context=context,
                apply_mutation=apply,
                reobserve_ownership=lambda: self._ownership(
                    require_takeover_fence=action.takeover_fence_required
                ),
                reobserve_plan=lambda: self._plan(
                    self._ownership(require_takeover_fence=action.takeover_fence_required),
                    state,
                ),
                receipt_store=self.store,
            )
        except RoutePlanningProgress:
            # No effects were submitted by the empty plan. Keep the action
            # pending so its next cycle can adopt and plan with fresh authority.
            if self.store.load_pending_mutation() is not None or not context.matches(
                self._ownership(require_takeover_fence=action.takeover_fence_required)
            ):
                raise RuntimeError("route progress lost exact quiescent authority") from None
            return RepairDisposition.DEFERRED
        if result.receipt is None or result.committed_state is None:
            raise RuntimeError("route reconciliation did not produce an exact durable receipt")
        synchronize_authority_labels = getattr(
            self.backend,
            "synchronize_authority_labels",
            None,
        )
        if callable(synchronize_authority_labels):
            synchronize_authority_labels(ledger)
        self.store.save_transition(result.committed_state)
        protection = getattr(self.data_plane, "destination_protection", None)
        if protection is not None:
            protection.retire(
                frozenset(
                    route.prefix
                    for route in self._routes(ledger)
                    if isinstance(route, ManagedRouteSnapshot)
                )
            )
        return None

    @staticmethod
    def _mutation_predecessor_matches(
        mutation: RouteMutation, recorded: ManagedRouteOwnership | None
    ) -> bool:
        if recorded is None or (
            recorded.cluster_id != mutation.cluster_id
            or recorded.route_target != mutation.route_target
        ):
            return False
        if recorded.kind is mutation.route_kind:
            return True
        rollback = mutation.rollback
        # A kind change replaces an existing HA route. Its rollback snapshot
        # must prove the old cloud authority; the backend rechecks that exact
        # snapshot before effects and restores it on compensation.
        return (
            mutation.kind is RouteMutationKind.REPLACE
            and rollback is not None
            and rollback.allocation_id == mutation.allocation_id
            and all(
                dict(rollback.labels).get(key) == value
                for key, value in NebiusSDKRouteBackend._authority_labels(
                    cluster_id=recorded.cluster_id,
                    allocation_id=rollback.allocation_id,
                    route_target=recorded.route_target,
                    route_kind=recorded.kind,
                ).items()
            )
        )

    def _apply_mutation(
        self, mutation: RouteMutation, ledger: dict[str, ManagedRouteOwnership]
    ) -> None:
        self._admit_effect()
        pending = self.store.load_pending_mutation()
        if pending is None or pending.mutation != mutation:
            raise RuntimeError("route mutation lacks an exact durable pending intent")
        if mutation.route_id:
            recorded = ledger.get(mutation.route_id)
            if recorded is None and self._recover_terminal_successor_ledger(
                pending,
                ledger,
            ):
                return
            if not self._mutation_predecessor_matches(mutation, recorded):
                raise RuntimeError("route mutation lacks exact durable management authority")
        protection = getattr(self.data_plane, "destination_protection", None)
        if protection is not None and mutation.kind is not RouteMutationKind.DELETE:
            if mutation.route_kind is ManagedRouteKind.BGP:
                protection.admit(frozenset({mutation.prefix}))
            else:
                protection.install()
        self.backend.verify_target(mutation.route_target)
        try:
            route_id = self.backend.apply_mutation(mutation)
        except RouteReplacementCompensated as error:
            self._record_compensated_route(
                mutation,
                error.restored_route_id,
                ledger,
            )
            raise RuntimeError(str(error)) from error
        self.backend.verify_target(mutation.route_target)
        if mutation.kind is RouteMutationKind.DELETE:
            if mutation.route_id:
                ledger.pop(mutation.route_id, None)
        else:
            route_id = route_id or self.backend.recover_created_route(mutation)
            if not route_id:
                raise RuntimeError("route mutation did not expose an exact route identity")
            if mutation.route_id and mutation.route_id != route_id:
                ledger.pop(mutation.route_id, None)
            ledger[route_id] = ManagedRouteOwnership(
                cluster_id=mutation.cluster_id,
                kind=mutation.route_kind,
                route_target=mutation.route_target,
            )
        self.store.save_ledger(ledger)
        completed = self.store.load_pending_mutation()
        if completed is None:
            raise RuntimeError("route mutation checkpoint disappeared before completion")
        self.store.clear_pending_mutation(completed)

    def _recover_terminal_successor_ledger(
        self,
        pending: PendingRouteMutation,
        ledger: Mapping[str, ManagedRouteOwnership],
    ) -> bool:
        """Clear an intent only after exact cloud and successor-ledger reproof."""

        mutation = pending.mutation
        if not mutation.route_id or mutation.route_id in ledger:
            return False
        delete_complete = (
            mutation.kind is RouteMutationKind.DELETE
            and pending.phase is RouteMutationPhase.ORIGINAL_ABSENT
        )
        replacement_complete = (
            mutation.kind is RouteMutationKind.REPLACE
            and pending.phase is RouteMutationPhase.DESIRED_PRESENT
        )
        if not delete_complete and not replacement_complete:
            return False

        self.backend.verify_target(mutation.route_target)
        if delete_complete:
            if not self.backend.recover_deleted_route(mutation):
                raise RuntimeError("completed route deletion changed after ledger commit")
        else:
            route_id = self.backend.apply_mutation(mutation)
            route_id = route_id or self.backend.recover_created_route(mutation)
            expected = ManagedRouteOwnership(
                cluster_id=mutation.cluster_id,
                kind=mutation.route_kind,
                route_target=mutation.route_target,
            )
            if not route_id or ledger.get(route_id) != expected:
                raise RuntimeError("route mutation lacks exact successor management authority")
        self.backend.verify_target(mutation.route_target)

        completed = self.store.load_pending_mutation()
        if completed != pending:
            raise RuntimeError("route mutation checkpoint changed during ledger recovery")
        self.store.clear_pending_mutation(completed)
        return True

    def established_context(self) -> ControllerRouteContext | None:
        """Verify existing published route authority without native path health.

        This observation never authorizes promotion or a mutation. A retained
        intent plan must still agree with the committed receipt and exact cloud
        route ledger; a VICI/FRR outage alone cannot invalidate that authority.
        """
        try:
            value = self.store.load_route_reconciliation_receipt()
            if value is None or self.store.load_pending_mutation() is not None:
                return None
            receipt = RouteReconciliationReceipt.from_mapping(value)
            ownership = self._current_ownership(require_takeover_fence=False)
            if ownership is None or not receipt.context.matches(ownership):
                return None
            ledger = self.store.load_ledger()
            existing = self._routes(ledger)
            prefixes = frozenset(
                r.prefix
                for r in existing
                if isinstance(r, ManagedRouteSnapshot)
                and r.ownership.cluster_id == self.binding.cluster_id
                and r.ownership.kind is ManagedRouteKind.BGP
            )
            retained = BGPRouteReadiness.normalize(
                configured_sessions=("retained-intent",),
                established_sessions=("retained-intent",),
                required_prefixes=prefixes,
                learned_prefixes=prefixes,
                usable_xfrm_prefixes=prefixes,
                observed_import_policy_digest=self.expected_import_policy_digest,
                committed_import_policy_digest=self.expected_import_policy_digest,
            )
            transition = self.store.load_transition(now=self.clock())
            plan = self.reconciler.plan(
                ownership=ownership,
                static_manifest=self.static_manifest,
                bgp=retained,
                existing_routes=existing,
                state=transition,
                now=self.clock(),
            )
            # This read proves retained publication, not a healthy observation.
            # Preserve the committed withdrawal counters instead of resetting
            # them with the synthetic retained-prefix inventory.
            plan = replace(plan, next_state=transition)
            if (
                plan.mutations
                or plan.blocked_reasons
                or receipt.plan_digest != self._plan_digest(plan)
            ):
                return None
            return ControllerRouteContext(
                owner_node_id=receipt.context.owner_node_id,
                allocation_id=receipt.context.allocation_id,
                ownership_epoch=receipt.context.ownership_epoch,
                generation_id=receipt.context.generation_id,
                digests=DigestSet(
                    receipt.context.configuration_digest,
                    receipt.context.static_routes_digest,
                    receipt.context.bgp_policy_digest,
                ),
                route_runtime_id=self.binding.route_runtime_id,
                ownership_incarnation=receipt.context.ownership_incarnation,
                operation_id=receipt.context.operation_id,
            )
        except (RuntimeError, ValueError, OSError):
            return None

    def pending_mutation_context(self) -> ControllerRouteContext | None:
        """Return the authority of this binding's unfinished route mutation.

        ``reconcile`` records each mutation before calling the backend. If that
        call fails or times out, the record stays and ``established_context``
        cannot prove the publication until a later ``reconcile`` finishes it.
        The record is returned only when it belongs to this binding and its
        context still matches the current exact allocation ownership; anything
        else returns None, so the controller keeps its fail-closed path. This
        observation proves no publication and authorizes no mutation by itself.
        """
        try:
            pending = self.store.load_pending_mutation()
            if pending is None:
                return None
            mutation = pending.mutation
            context = pending.context
            if not (
                context.cluster_id == self.binding.cluster_id
                and mutation.cluster_id == self.binding.cluster_id
                and mutation.allocation_id == self.binding.shared_allocation_id
                and mutation.route_target in self.binding.route_targets
            ):
                return None
            ownership = self._current_ownership(require_takeover_fence=False)
            if ownership is None or not context.matches(ownership):
                return None
            return ControllerRouteContext(
                owner_node_id=context.owner_node_id,
                allocation_id=context.allocation_id,
                ownership_epoch=context.ownership_epoch,
                generation_id=context.generation_id,
                digests=DigestSet(
                    context.configuration_digest,
                    context.static_routes_digest,
                    context.bgp_policy_digest,
                ),
                route_runtime_id=self.binding.route_runtime_id,
                ownership_incarnation=context.ownership_incarnation,
                operation_id=context.operation_id,
            )
        except (RuntimeError, ValueError, OSError):
            return None

    def route_refresh_required(self) -> bool:
        """Return whether the last receipt sample proved a learned-route change.

        True only when that same complete, unblocked observation for the
        receipt's own current ownership differed from the receipt in desired
        routes or withdrawal counters. Unknown evidence never sets it.
        """

        return self._route_refresh_required

    def receipt_context(self) -> ControllerRouteContext | None:
        self._route_refresh_required = False
        value = self.store.load_route_reconciliation_receipt()
        # An accepted mutation can still complete after BGP returns to the
        # previous plan. Its older receipt cannot prove settled publication.
        if value is None or self.store.load_pending_mutation() is not None:
            return None
        receipt = RouteReconciliationReceipt.from_mapping(value)
        # The durable receipt proves its promotion-time Stop/detach fence.  A
        # repaired former member may subsequently rejoin as a guarded passive;
        # validating the existing receipt therefore requires current exact
        # local alias ownership, not that the historical former owner remain
        # stopped forever.
        ownership = self._current_ownership(require_takeover_fence=False)
        if ownership is None:
            return None
        state = self.store.load_transition(now=self.clock())
        try:
            observed = self.data_plane.observe()
        except RuntimeError:
            # A current-owner restart can retain a durable route receipt while
            # FRR is intentionally unavailable behind the boot guard. Treat
            # the receipt as unproven until passive materialization completes;
            # this blocks promotion without blocking the materialization step.
            return None
        current_plan = self._plan(ownership, state, observed=observed)
        changed = bool(
            current_plan.mutations or receipt.plan_digest != self._plan_digest(current_plan)
        )
        if (
            set(current_plan.blocked_reasons)
            - {
                "configured-bgp-sessions-not-established",
                "required-bgp-prefixes-not-learned",
                "required-bgp-prefixes-lack-usable-xfrm-next-hop",
            }
            or changed
            or not receipt.context.matches(ownership)
        ):
            self._route_refresh_required = bool(
                changed and not current_plan.blocked_reasons and receipt.context.matches(ownership)
            )
            return None
        context = receipt.context
        return ControllerRouteContext(
            owner_node_id=context.owner_node_id,
            allocation_id=context.allocation_id,
            ownership_epoch=context.ownership_epoch,
            generation_id=context.generation_id,
            digests=DigestSet(
                context.configuration_digest,
                context.static_routes_digest,
                context.bgp_policy_digest,
            ),
            route_runtime_id=self.binding.route_runtime_id,
            ownership_incarnation=context.ownership_incarnation,
            operation_id=context.operation_id,
        )

    @staticmethod
    def _plan_digest(plan: object) -> str:
        from nebius_vpngw.deploy.vm_ha_routes import _route_plan_digest

        return _route_plan_digest(plan)  # type: ignore[arg-type]


class AcceptedPeerHeartbeatStore(Protocol):
    """Durable last-authenticated-heartbeat port used only as stale parity evidence."""

    def load_accepted_peer_heartbeat(self, peer_node_id: str) -> PeerHeartbeat | None: ...


class BoundPeerRuntime:
    """Explicit service-loop peer port; no hidden thread or ownership claim."""

    def __init__(
        self,
        exchange: PeerStateExchange,
        *,
        clock: Callable[[], float],
        peer_node_id: str,
        heartbeat_store: AcceptedPeerHeartbeatStore | None = None,
        evidence_tracker: PeerEvidenceTracker | None = None,
    ) -> None:
        self.exchange = exchange
        self.clock = clock
        self.peer_node_id = peer_node_id
        self.heartbeat_store = heartbeat_store
        self.evidence_tracker = evidence_tracker
        self._record_lock = threading.Lock()
        heartbeat = (
            heartbeat_store.load_accepted_peer_heartbeat(peer_node_id)
            if heartbeat_store is not None
            else None
        )
        # A cached heartbeat proves only the last authenticated peer generation.
        # It is deliberately never fresh across a controller-process restart.
        self._record: tuple[PeerHeartbeat | None, float | None] = (heartbeat, None)

    def poll(self, *, timeout_seconds: float) -> PeerHeartbeat:
        heartbeat, _replay = self.exchange.receive(timeout_seconds=timeout_seconds)
        if self.evidence_tracker is not None:
            heartbeat = self.evidence_tracker.accept(heartbeat)
        with self._record_lock:
            self._record = heartbeat, self.clock()
        return heartbeat

    def send(self, heartbeat: PeerHeartbeat, *, timeout_seconds: float = 2.0) -> None:
        self.exchange.send(heartbeat, timeout_seconds=timeout_seconds)

    def observe(self) -> tuple[PeerHeartbeat | None, float | None]:
        with self._record_lock:
            return self._record

    def prepare(self, heartbeat: PeerHeartbeat) -> PeerHeartbeat:
        if self.evidence_tracker is None:
            raise RuntimeError("independent heartbeat evidence tracker unavailable")
        return self.evidence_tracker.issue(heartbeat)


@dataclass(frozen=True)
class VMHARuntimePorts:
    """Complete providers and handlers consumed by the activation task."""

    binding: VMHARuntimeBinding
    local: VMHARuntimeNodeBinding
    peer: VMHARuntimeNodeBinding
    sdk: RenewableNebiusSDK
    cloud: BoundCloudRuntime
    data_plane: LocalDataPlanePort
    routes: BoundRouteRuntime
    peer_runtime: BoundPeerRuntime
    credential_bundle: CredentialBundle
    mtls_snapshot_provider: Callable[[], MTLSSnapshot]
    auto_healing_policy_provider: Callable[[], tuple[str, str]]
    tunnel_recovery_provider: Callable[[], dict[str, Any] | None] = lambda: None

    @quiet_routing_safety()
    def sample_local_health(
        self,
        *,
        config_path: Path,
        state_dir: Path,
        deadline: float,
        clock: Callable[[], float],
    ) -> LocalReadiness:
        """Collect through isolated read-only adapters, never the controller's callbacks."""
        from .tunnel_runtime import ControllerTunnelRuntime

        if not isinstance(self.data_plane, SystemDataPlaneRuntime):
            raise RuntimeError("bounded local health collector unavailable")
        data_plane = copy.copy(self.data_plane)
        data_plane.expected_bgp_exports = dict(self.data_plane.expected_bgp_exports)
        data_plane.effective_export_provider = None
        data_plane.observation_deadline = deadline
        data_plane.monotonic_clock = clock
        routes = copy.copy(self.routes)
        routes.data_plane = data_plane
        routes.bgp_policies = copy.deepcopy(self.routes.bgp_policies)
        routes.static_readiness_provider = None
        routes.bgp_override_readiness_provider = None
        routes.passive_bgp_policy_provider = None
        isolated_ports = replace(self, data_plane=data_plane, routes=routes)
        # Construction only binds read-only collectors on the isolated copies.
        # No step(), authority(), revalidate() or effect is admitted here.
        local = ControllerTunnelRuntime(config_path, state_dir, None, isolated_ports, clock=clock)
        local.effects.effect_deadline = deadline
        local.effects.observe = local.effects.observe_readonly  # type: ignore[method-assign]
        if data_plane.destination_protection is not None:
            data_plane.destination_protection = copy.copy(data_plane.destination_protection)
            data_plane.destination_protection.run = lambda argv, **_kwargs: data_plane._run(*argv)
        protection_ready = (
            data_plane.destination_protection is not None
            and data_plane.destination_protection.ready()
        )
        try:
            observed = data_plane.observe(
                active_export_alternatives=local.serving_export_alternatives()
            )
        except RuntimeError:
            if clock() >= deadline:
                raise TimeoutError("local health collection deadline exceeded") from None
            return LocalReadiness(
                bool(getattr(data_plane, "confirmed_services", False)),
                False,
                False,
                False,
                sample_complete=False,
                protection_ready=protection_ready,
            )

        def completed_observation(
            *, active_export_alternatives: tuple[Mapping[str, frozenset[str]], ...] = ()
        ) -> LocalDataPlaneObservation:
            if active_export_alternatives:
                raise RuntimeError("completed health sample cannot change export policy")
            return observed

        data_plane.observe = completed_observation  # type: ignore[method-assign]
        result = routes.readiness(strict=True)
        intended = (
            json.loads(data_plane.state_path.read_text()) if data_plane.state_path.exists() else {}
        )
        if intended.get("mode") == DataPlaneMode.ACTIVE.value and not observed.forwarding_enabled:
            result = replace(
                result,
                service_healthy=False,
                degraded_reasons=(*result.degraded_reasons, "forwarding-disabled"),
            )
        result = replace(
            result,
            serving_ready=bool(
                intended.get("mode") == DataPlaneMode.ACTIVE.value
                and observed.forwarding_enabled
                and result.promotion_ready
            ),
        )
        from .tunnels import STATE_NAME, read_state

        if (state_dir / STATE_NAME).exists():
            operation = read_state(state_dir / STATE_NAME)["operation"]
            if operation is not None and operation["phase"] not in {"failed", "succeeded"}:
                policy = next(
                    (
                        policy
                        for policy in connection_policies(local.cfg)
                        if policy.name == operation.get("connection")
                    ),
                    None,
                )
                if policy is None or not policy.eligible or policy.mode != "bgp":
                    # Static suspension retains only its bounded service grace.
                    # BGP keeps forwarding while selector verification completes:
                    # its fresh native path proof, not pending intent, decides
                    # health. Unhealthy/unknown observations remain fail-closed.
                    result = replace(
                        result,
                        sample_complete=False,
                        serving_ready=False,
                        static_ready=False,
                        bgp_ready=False,
                        xfrm_ready=False,
                        cold_standby_ready=False,
                    )
        if clock() >= deadline:
            raise TimeoutError("local health collection deadline exceeded")
        return result

    def providers(self) -> dict[str, Callable[..., object]]:
        return {
            "peer": self.peer_runtime.observe,
            "readiness": self.routes.readiness,
            "cloud": self.cloud.observe,
            "data_plane": self.data_plane.mode,
            "routes": self.routes.receipt_context,
            "route_refresh_required": self.routes.route_refresh_required,
            "established_routes": self.routes.established_context,
            "pending_route_mutation": self.routes.pending_mutation_context,
        }

    def _require_action_identity(self, action: ControllerAction) -> None:
        if not (
            action.allocation_id == self.binding.shared_allocation_id
            and action.generation_id == self.binding.generation_id
            and action.digests
            == DigestSet(
                self.binding.configuration_digest,
                self.binding.static_routes_digest,
                self.binding.bgp_policy_digest,
            )
        ):
            raise RuntimeError("controller action does not match the installed runtime binding")

    def require_repair_authority(self, action: ControllerAction) -> None:
        """Reobserve the exact repair owner; the caller supplies its absolute budget."""
        self._require_action_identity(action)
        if (
            action.kind is not ActionKind.REPAIR_LOCAL_DATAPLANE
            or action.target_node_id != self.local.node_id
        ):
            raise RuntimeError("local repair action identity changed")
        cloud = self.cloud.observe()
        if action.repair_mode is DataPlaneMode.PASSIVE:
            peer, received_at = self.peer_runtime.observe()
            now = self.peer_runtime.clock()
            admitted = bool(
                cloud.passive_attachment_exact(self.local.node_id, self.peer.node_id)
                and peer is not None
                and peer.node_id == peer.observed_owner_id == self.peer.node_id
                and received_at is not None
                and peer.authority_fresh(now)
                and peer.local_service_fresh(now)
            )
        else:
            admitted = cloud.local_attachment_exact(self.local.node_id)
        if not (
            admitted
            and cloud.ownership_epoch == action.ownership_epoch
            and self.data_plane.mode() is action.repair_mode
        ):
            raise RuntimeError("local repair ownership changed")

    def handlers(self) -> dict[ActionKind, Callable[[ControllerAction], None | RepairDisposition]]:
        former_actions = {
            ActionKind.STOP_FORMER_OWNER,
            ActionKind.DETACH_FORMER_ATTACHMENT,
        }

        def checked(
            expected_kind: ActionKind,
            handler: Callable[[ControllerAction], None | RepairDisposition],
        ):
            def apply(action: ControllerAction) -> None | RepairDisposition:
                expected_target = (
                    self.peer.node_id if expected_kind in former_actions else self.local.node_id
                )
                if action.kind is not expected_kind or action.target_node_id != expected_target:
                    raise RuntimeError("controller action has the wrong kind or target identity")
                self._require_action_identity(action)
                from ...ha_activation import command_deadline
                from ..local_commands import CURRENT, CommandBudget

                state_path = getattr(self.data_plane, "state_path", None)
                deadline = (
                    command_deadline(state_dir=state_path.parent)
                    if state_path is not None
                    and expected_kind
                    not in {
                        ActionKind.INSTALL_COLD_START_GUARD,
                        ActionKind.DISABLE_ACTIVE,
                    }
                    else None
                )
                if deadline is None:
                    return handler(action)
                token = CURRENT.set(CommandBudget(deadline))
                try:
                    # SDK requests and accepted-operation polling share the same
                    # allowance as native commands; no later call gets a fresh timeout.
                    with vm_ha_observation_budget(seconds=deadline - time.monotonic()):
                        return handler(action)
                finally:
                    CURRENT.reset(token)

            return apply

        def enable(action: ControllerAction) -> None:
            self.credential_bundle.revalidate()
            if not self.cloud.observe().local_attachment_exact(self.local.node_id):
                raise RuntimeError("active forwarding requires exact current allocation ownership")
            if not self.routes.readiness().promotion_ready:
                raise RuntimeError("active forwarding requires fresh local readiness")
            expected = BoundRouteRuntime._context(action, self.binding.cluster_id)
            current_receipt = self.routes.receipt_context()
            if current_receipt is None:
                raise RuntimeError("active forwarding requires the exact current route receipt")
            if not current_receipt.operation_id or current_receipt != ControllerRouteContext(
                owner_node_id=expected.owner_node_id,
                allocation_id=expected.allocation_id,
                ownership_epoch=expected.ownership_epoch,
                generation_id=expected.generation_id,
                digests=DigestSet(
                    expected.configuration_digest,
                    expected.static_routes_digest,
                    expected.bgp_policy_digest,
                ),
                route_runtime_id=self.binding.route_runtime_id,
                ownership_incarnation=expected.ownership_incarnation,
                operation_id=current_receipt.operation_id,
            ):
                raise RuntimeError("active forwarding requires the exact current route receipt")
            self.data_plane.enable_active(action)

        def confirm(action: ControllerAction) -> None:
            before = self.cloud.observe()
            if before.ownership_epoch != action.ownership_epoch:
                raise RuntimeError("candidate ownership revision changed before confirmation")
            self.cloud.confirm_candidate(action)
            after = self.cloud.observe()
            if not (
                after.ownership_epoch == action.ownership_epoch
                and after.transfer_complete(self.local.node_id)
            ):
                raise RuntimeError("candidate ownership is not exact after confirmation")

        def repair(action: ControllerAction) -> RepairDisposition:
            repair_local = getattr(self.data_plane, "repair_local", None)
            if not callable(repair_local):
                raise RuntimeError("local data-plane repair is unavailable")
            from ..local_commands import CURRENT, CommandBudget

            if action.repair_deadline_at is None:
                raise RuntimeError("local repair deadline is unavailable")
            deadline = action.repair_deadline_at - 1.0
            inherited = CURRENT.get()
            if inherited is not None:
                deadline = min(deadline, inherited.deadline)
            token = CURRENT.set(CommandBudget(deadline))
            disposition = None
            try:
                try:
                    with vm_ha_observation_budget(
                        seconds=deadline - self.peer_runtime.clock(), clock=self.peer_runtime.clock
                    ):
                        self.require_repair_authority(action)
                        disposition = repair_local(action)
                except TimeoutError:
                    # A returned terminal attempt includes verified failure
                    # fencing. Context-exit expiry must not erase its receipt.
                    # Admission/repair exceptions and deferred work still fail.
                    if disposition is not RepairDisposition.ATTEMPTED:
                        raise
                return disposition
            finally:
                CURRENT.reset(token)

        def prepare_candidate(action: ControllerAction) -> None:
            observation = self.cloud.observe()
            if not observation.local_attachment_exact(self.local.node_id):
                raise RuntimeError(
                    "candidate tunnel preparation requires exact current allocation ownership"
                )
            if action.takeover_fence_required and not observation.transfer_complete(
                self.local.node_id
            ):
                raise RuntimeError(
                    "candidate tunnel preparation requires the completed transfer fence"
                )
            prepare = getattr(self.data_plane, "prepare_candidate", None)
            if not callable(prepare):
                raise RuntimeError("candidate tunnel preparation is unavailable")
            prepare(action)

        def prepare_origination(action: ControllerAction) -> None:
            def revalidate() -> None:
                self.credential_bundle.revalidate()
                self._require_action_identity(action)
                observation = self.cloud.observe()
                if not (
                    observation.local_attachment_exact(self.local.node_id)
                    and observation.ownership_epoch == action.ownership_epoch
                    and (
                        not action.takeover_fence_required
                        or observation.transfer_complete(self.local.node_id)
                    )
                ):
                    raise RuntimeError("owner origination allocation or transfer fence changed")

            self.data_plane.prepare_owner_origination(action, revalidate)

        return {
            ActionKind.INSTALL_COLD_START_GUARD: checked(
                ActionKind.INSTALL_COLD_START_GUARD, self.data_plane.install_guard
            ),
            ActionKind.ENTER_PASSIVE: checked(
                ActionKind.ENTER_PASSIVE, self.data_plane.enter_passive
            ),
            ActionKind.DISABLE_ACTIVE: checked(
                ActionKind.DISABLE_ACTIVE, self.data_plane.disable_active
            ),
            ActionKind.REPAIR_LOCAL_DATAPLANE: checked(ActionKind.REPAIR_LOCAL_DATAPLANE, repair),
            ActionKind.STOP_FORMER_OWNER: checked(
                ActionKind.STOP_FORMER_OWNER, self.cloud.stop_former
            ),
            ActionKind.DETACH_FORMER_ATTACHMENT: checked(
                ActionKind.DETACH_FORMER_ATTACHMENT, self.cloud.detach_former
            ),
            ActionKind.DETACH_CANDIDATE_FOR_REPROOF: checked(
                ActionKind.DETACH_CANDIDATE_FOR_REPROOF,
                self.cloud.detach_candidate_for_reproof,
            ),
            ActionKind.ATTACH_CANDIDATE: checked(
                ActionKind.ATTACH_CANDIDATE,
                self.cloud.attach_candidate,
            ),
            ActionKind.CONFIRM_CANDIDATE_OWNERSHIP: checked(
                ActionKind.CONFIRM_CANDIDATE_OWNERSHIP,
                confirm,
            ),
            ActionKind.PREPARE_CANDIDATE_DATAPLANE: checked(
                ActionKind.PREPARE_CANDIDATE_DATAPLANE,
                prepare_candidate,
            ),
            ActionKind.PREPARE_OWNER_ORIGINATION: checked(
                ActionKind.PREPARE_OWNER_ORIGINATION, prepare_origination
            ),
            ActionKind.RECONCILE_ROUTES: checked(
                ActionKind.RECONCILE_ROUTES, self.routes.reconcile
            ),
            ActionKind.ENABLE_ACTIVE: checked(ActionKind.ENABLE_ACTIVE, enable),
        }

    def heartbeat(
        self,
        *,
        boot_id: str,
        sequence: int,
        clock: float,
        snapshot: ControllerSnapshot | None,
        local_readiness: LocalReadiness | None = None,
        evidence: HeartbeatEvidence | None = None,
    ) -> PeerHeartbeat:
        """Publish one fresh controller observation without another cloud read."""

        digests = DigestSet(
            self.binding.configuration_digest,
            self.binding.static_routes_digest,
            self.binding.bgp_policy_digest,
        )
        if snapshot is not None and not (
            snapshot.boot_id == boot_id
            and snapshot.cluster_id == self.binding.cluster_id
            and snapshot.local_node_id == self.local.node_id
            and snapshot.peer_node_id == self.peer.node_id
            and snapshot.configured_role.value == self.local.role.value
            and snapshot.local_generation_id == self.binding.generation_id
            and snapshot.local_digests == digests
            and snapshot.cloud.allocation_id == self.binding.shared_allocation_id
        ):
            raise RuntimeError("heartbeat observation does not match the local runtime binding")

        mtls = self.mtls_snapshot_provider()
        auto_healing_state, auto_healing_digest = self.auto_healing_policy_provider()
        cloud = snapshot.cloud if snapshot is not None else None
        readiness = local_readiness or LocalReadiness(
            False, False, False, False, sample_complete=False
        )
        data_plane_mode = (
            snapshot.data_plane_mode if snapshot is not None else DataPlaneMode.BLOCKED
        )
        active_ready = bool(
            cloud is not None
            and data_plane_mode is DataPlaneMode.ACTIVE
            and cloud.local_attachment_exact(self.local.node_id)
        )
        passive_ready = bool(
            cloud is not None
            and data_plane_mode is DataPlaneMode.PASSIVE
            and cloud.authoritative
            and cloud.allocation_id
            and cloud.ownership_epoch
            and cloud.observed_owner_node_id == self.peer.node_id
            and cloud.former_owner_node_id == self.peer.node_id
            and cloud.former_attachment_exact
            and cloud.candidate_attachment_absent
        )
        return PeerHeartbeat(
            cluster_id=self.binding.cluster_id,
            node_id=self.local.node_id,
            boot_id=boot_id,
            sequence=sequence,
            sent_at=datetime.fromtimestamp(clock, timezone.utc).isoformat().replace("+00:00", "Z"),
            configured_role=self.local.role.value,
            observed_owner_id=cloud.observed_owner_node_id if cloud is not None else None,
            generation_id=self.binding.generation_id,
            mtls_epoch=mtls.epoch,
            certificate_fingerprint=mtls.certificate_fingerprint,
            digests=digests,
            service_healthy=readiness.service_healthy,
            data_plane_mode=data_plane_mode.value,
            origination_ready=bool(
                data_plane_mode is DataPlaneMode.ORIGINATING
                and cloud is not None
                and cloud.local_attachment_exact(self.local.node_id)
                and snapshot is not None
                and not snapshot.apply_locked
                and not snapshot.transfer_inhibited
                and snapshot.guard_boot_id == boot_id
                and readiness.origination_ready
            ),
            fault_category=readiness.fault_category.value,
            authority_ready=bool(
                active_ready
                and snapshot is not None
                and snapshot.guard_boot_id == boot_id
                and not snapshot.apply_locked
                and readiness.protection_ready
                and evidence is not None
                and evidence.cloud_status in {"complete", "in-progress"}
                and evidence.cloud_age_seconds is not None
                and evidence.cloud_age_seconds < 30
            ),
            coverage_state=(
                "unknown"
                if not readiness.sample_complete
                else "healthy"
                if readiness.promotion_ready
                else "unhealthy"
            ),
            required_destinations=readiness.required_destinations,
            covered_destinations=readiness.covered_destinations,
            route_ready=readiness.transfer_ready,
            promotion_ready=bool(
                evidence is not None
                and evidence.cloud_status == "complete"
                and evidence.cloud_age_seconds is not None
                and evidence.cloud_age_seconds < 30
                and evidence.state == "healthy"
                and (readiness.serving_ready if active_ready else readiness.transfer_ready)
                and (active_ready or passive_ready)
            ),
            auto_healing_policy_state=auto_healing_state,
            auto_healing_policy_digest=auto_healing_digest,
            tunnel_recovery=self.tunnel_recovery_provider(),
            evidence=evidence or HeartbeatEvidence(),
        )

    def fence_repair_verification(self, repair: RepairAttempt) -> None:
        """Fence locally before teardown can wait for any ordinary writer."""

        action = ControllerAction(
            kind=ActionKind.DISABLE_ACTIVE,
            operation_id=f"{repair.operation_id}:verification-fence",
            boot_id=repair.boot_id,
            target_node_id=self.local.node_id,
            allocation_id=self.binding.shared_allocation_id,
            ownership_epoch=repair.ownership_epoch,
            generation_id=self.binding.generation_id,
            digests=DigestSet(
                self.binding.configuration_digest,
                self.binding.static_routes_digest,
                self.binding.bgp_policy_digest,
            ),
        )
        self.data_plane.emergency_fence(action)

    def install_shutdown_guard(self, *, boot_id: str) -> None:
        """Restore the local fail-closed data plane without cloud authority."""

        action = ControllerAction(
            kind=ActionKind.INSTALL_COLD_START_GUARD,
            operation_id=f"{boot_id}:shutdown-guard:{self.local.node_id}",
            boot_id=boot_id,
            target_node_id=self.local.node_id,
            allocation_id=self.binding.shared_allocation_id,
            ownership_epoch="shutdown",
            generation_id=self.binding.generation_id,
            digests=DigestSet(
                self.binding.configuration_digest,
                self.binding.static_routes_digest,
                self.binding.bgp_policy_digest,
            ),
        )
        self.handlers()[ActionKind.INSTALL_COLD_START_GUARD](action)

    def close(self) -> None:
        self.sdk.close()


def _split_endpoint(value: str) -> tuple[str, int]:
    host, separator, port_text = value.rpartition(":")
    if not separator or not host:
        raise ValueError("VM-HA peer endpoint must contain host and port")
    try:
        port = int(port_text)
    except ValueError:
        raise ValueError("VM-HA peer endpoint port is invalid") from None
    if not 1 <= port <= 65535:
        raise ValueError("VM-HA peer endpoint port is invalid")
    return host, port


def _tunnel_is_bgp_enabled(tunnel: Mapping[str, object]) -> bool:
    return str(tunnel.get("ha_role") or "active") != "disable"


def _configured_bgp_sessions(
    config: Mapping[str, object], bgp_records: list[object]
) -> frozenset[str]:
    expected_connections = {
        str(record.get("connection"))
        for record in bgp_records
        if isinstance(record, Mapping) and record.get("connection")
    }
    if not expected_connections:
        return frozenset()
    connections = config.get("connections")
    if not isinstance(connections, list):
        raise ValueError("VM-HA BGP runtime requires resolved node connections")
    found_connections: set[str] = set()
    sessions: set[str] = set()
    for connection in connections:
        if not isinstance(connection, Mapping):
            raise ValueError("VM-HA resolved connection is malformed")
        connection_name = str(connection.get("name") or "")
        if connection_name not in expected_connections:
            continue
        found_connections.add(connection_name)
        tunnels = connection.get("tunnels")
        if not isinstance(tunnels, list):
            raise ValueError("VM-HA BGP connection has no resolved tunnels")
        for tunnel in tunnels:
            if not isinstance(tunnel, Mapping):
                raise ValueError("VM-HA BGP tunnel is malformed")
            if not _tunnel_is_bgp_enabled(tunnel):
                continue
            peer = str(tunnel.get("inner_remote_ip") or "")
            if peer:
                try:
                    ipaddress.ip_address(peer)
                except ValueError:
                    raise ValueError("VM-HA BGP peer address is invalid") from None
                sessions.add(peer)
    if found_connections != expected_connections:
        raise ValueError("VM-HA BGP manifest does not match resolved node sessions")
    return frozenset(sessions)


def _expected_bgp_exports(
    config: Mapping[str, object], bgp_records: list[object]
) -> dict[str, frozenset[str]]:
    expected_connections = {
        str(record.get("connection"))
        for record in bgp_records
        if isinstance(record, Mapping) and record.get("connection")
    }
    gateway = config.get("gateway")
    local_prefixes = (
        tuple(gateway.get("local_prefixes") or ()) if isinstance(gateway, Mapping) else ()
    )
    try:
        normalized_local = frozenset(
            str(ipaddress.ip_network(str(prefix), strict=False)) for prefix in local_prefixes
        )
    except ValueError:
        raise ValueError("VM-HA local BGP export prefix is invalid") from None
    exports: dict[str, frozenset[str]] = {}
    connections = config.get("connections")
    if not isinstance(connections, list):
        connections = []
    for connection in connections:
        if not isinstance(connection, Mapping):
            raise ValueError("VM-HA resolved connection is malformed")
        connection_name = str(connection.get("name") or "")
        if connection_name not in expected_connections:
            continue
        bgp = connection.get("bgp")
        advertise = (
            not isinstance(bgp, Mapping) or bgp.get("advertise_local_prefixes", True) is True
        )
        tunnels = connection.get("tunnels")
        if not isinstance(tunnels, list):
            raise ValueError("VM-HA BGP connection has no resolved tunnels")
        for tunnel in tunnels:
            if not isinstance(tunnel, Mapping):
                raise ValueError("VM-HA BGP tunnel is malformed")
            if not _tunnel_is_bgp_enabled(tunnel):
                continue
            peer = str(tunnel.get("inner_remote_ip") or "")
            if peer:
                exports[peer] = normalized_local if advertise else frozenset()
    if set(exports) != set(_configured_bgp_sessions(config, bgp_records)):
        raise ValueError("VM-HA BGP export policy does not match resolved node sessions")
    return exports


def _expected_import_policy_digest(config: Mapping[str, object], bgp_records: list[object]) -> str:
    expected_by_connection = {
        str(record.get("connection")): tuple(record.get("remote_prefixes") or ())
        for record in bgp_records
        if isinstance(record, Mapping) and record.get("connection")
    }
    policy: dict[str, Iterable[str]] = {}
    enforcement = {p.connection: p for p in compile_policies(dict(config))}
    enforced_maps: dict[tuple[int, int], list[str]] = {}
    enforced_bindings: list[str] = []
    connections = config.get("connections")
    if not isinstance(connections, list):
        connections = []
    for connection in connections:
        if not isinstance(connection, Mapping):
            raise ValueError("VM-HA resolved connection is malformed")
        connection_name = str(connection.get("name") or "")
        if connection_name not in expected_by_connection:
            continue
        tunnels = connection.get("tunnels")
        if not isinstance(tunnels, list):
            raise ValueError("VM-HA BGP connection has no resolved tunnels")
        for tunnel in tunnels:
            if not isinstance(tunnel, Mapping):
                raise ValueError("VM-HA BGP tunnel is malformed")
            if not _tunnel_is_bgp_enabled(tunnel):
                continue
            peer = str(tunnel.get("inner_remote_ip") or "")
            if peer:
                policy[peer] = expected_by_connection[connection_name]
                selected = enforcement.get(connection_name)
                if selected:
                    preference = (
                        200
                        if tunnel_preferred(dict(config), dict(connection), dict(tunnel))
                        else 100
                    )
                    enforced_maps[selected.table, preference] = bgp_policy_lines(
                        selected, preference
                    )
                    enforced_bindings.append(
                        f" neighbor {peer} route-map {bgp_import_map_name(selected, preference)} in"
                    )
    enforced_lines: list[str] = []
    for lines in enforced_maps.values():
        enforced_lines.extend(
            line
            for line in lines
            if not line.startswith("ip prefix-list") or line not in enforced_lines
        )
    enforced_lines.extend(enforced_bindings)
    return _policy_digest(
        policy, _enforced_import_policy("\n".join(enforced_lines), frozenset(policy))
    )


def _live_peer_binding_from_mtls(
    *,
    snapshot: MTLSSnapshot,
    binding: VMHARuntimeBinding,
    local: VMHARuntimeNodeBinding,
    peer: VMHARuntimeNodeBinding,
) -> VMHARuntimeNodeBinding:
    """Resolve the exact current peer Compute identity from managed mTLS state."""

    if (
        snapshot.cluster_id != binding.cluster_id
        or snapshot.node_id != local.node_id
        or snapshot.compute_id != local.compute_id
    ):
        raise RuntimeError("managed mTLS local identity does not match the VM-HA binding")
    current_peer = snapshot.current_peer
    if current_peer.node_id != peer.node_id or current_peer not in snapshot.peers:
        raise RuntimeError("managed mTLS has no exact current VM-HA peer identity")
    return peer.model_copy(update={"compute_id": current_peer.compute_id})


def build_runtime_ports(
    config: Mapping[str, object],
    *,
    state_dir: Path,
    replay_store: ReplayStateStore,
    peer_heartbeat_store: AcceptedPeerHeartbeatStore | None = None,
    sdk_factory: Callable[..., Any] = _default_sdk_factory,
    route_backend_factory: Callable[[Any], RouteBackend] = NebiusSDKRouteBackend,
    data_plane_factory: Callable[..., LocalDataPlanePort] = SystemDataPlaneRuntime,
    credential_bundle_factory: Callable[
        [VMHARuntimeBinding, VMHARuntimeNodeBinding], CredentialBundle
    ] = validate_installed_credential_bundle,
    mtls_snapshot_provider: Callable[[], MTLSSnapshot] | None = None,
    runner: CommandRunner = _run_command,
    clock: Callable[[], float] = time.time,
    monotonic_clock: Callable[[], float] | None = None,
    boot_id: str | None = None,
    identity_proof_mode: str = "online",
    systemd_invocation_id: str | None = None,
    active_preparer: Callable[[], None] | None = None,
    origination_verifier: Callable[[], bool] | None = None,
    blocked_preparer: Callable[[], None] | None = None,
    candidate_preparer: Callable[[], None] | None = None,
    route_admission: Callable[[], str] | None = None,
) -> VMHARuntimePorts:
    """Construct every runtime port without connecting it to the default service."""

    preserved_preflight = (
        _read_runtime_identity_record(state_dir / RUNTIME_IDENTITY_FILENAME)
        if boot_id is not None and identity_proof_mode == "systemd-controller"
        else None
    )
    if boot_id is not None:
        begin_runtime_identity_preflight(state_dir=state_dir, boot_id=boot_id)
    binding = VMHARuntimeBinding.model_validate(config.get("runtime_binding"))
    node = config.get("node")
    generation = config.get("generation")
    if not isinstance(node, Mapping) or not isinstance(generation, Mapping):
        raise ValueError("VM-HA node and generation are required")
    local_node_id = str(node.get("node_id") or "")
    nodes = {item.node_id: item for item in binding.nodes}
    if local_node_id not in nodes or len(nodes) != 2:
        raise ValueError("VM-HA runtime binding does not identify the local node")
    local = nodes[local_node_id]
    peer = next(item for item in binding.nodes if item.node_id != local_node_id)
    digests = generation.get("digests")
    readiness = config.get("readiness")
    expected_digests = {
        "configuration": binding.configuration_digest,
        "static_routes": binding.static_routes_digest,
        "bgp_policy": binding.bgp_policy_digest,
    }
    if not (
        config.get("cluster_id") == binding.cluster_id
        and node.get("role") == local.role.value
        and generation.get("generation_id") == binding.generation_id
        and isinstance(digests, Mapping)
        and dict(digests) == expected_digests
        and isinstance(readiness, Mapping)
        and readiness.get("generation_id") == binding.generation_id
        and isinstance(readiness.get("digests"), Mapping)
        and dict(readiness["digests"]) == expected_digests
        and set(readiness.get("required_node_ids") or ()) == set(nodes)
    ):
        raise ValueError("VM-HA runtime binding does not match the installed node generation")
    manifests = generation.get("logical_manifests")
    if not isinstance(manifests, Mapping):
        raise ValueError("VM-HA committed logical manifests are required")
    static_json = str(manifests.get("static_routes_json") or "")
    bgp_json = str(manifests.get("bgp_policy_json") or "")
    static_records = json.loads(static_json)
    if not isinstance(static_records, list):
        raise ValueError("VM-HA static route manifest must be a list")
    bgp_records = json.loads(bgp_json)
    if not isinstance(bgp_records, list):
        raise ValueError("VM-HA BGP policy manifest must be a list")
    configured_sessions = _configured_bgp_sessions(config, bgp_records)
    expected_bgp_exports = _expected_bgp_exports(config, bgp_records)
    expected_import_policy_digest = _expected_import_policy_digest(config, bgp_records)
    if boot_id is not None and not runtime_identity_binding_is_explicit(binding, local):
        record_runtime_identity_migration_required(state_dir=state_dir, boot_id=boot_id)
        raise VMHACredentialIdentityError("migration-required")
    try:
        credential_bundle = credential_bundle_factory(binding, local)
    except Exception:
        if boot_id is not None and binding.nebius_service_account_id is not None:
            _atomic_write_json(
                state_dir / RUNTIME_IDENTITY_FILENAME,
                {
                    "schema": RUNTIME_IDENTITY_SCHEMA,
                    "state": "blocked",
                    "reason": "credential-validation-failed",
                    "boot_id": boot_id,
                    "cluster_id": binding.cluster_id,
                    "node_id": local.node_id,
                    "generation_id": binding.generation_id,
                },
            )
        raise
    snapshot_provider = mtls_snapshot_provider or ManagedMTLSStore(state_dir / "mtls").snapshot

    def live_peer_binding() -> VMHARuntimeNodeBinding:
        return _live_peer_binding_from_mtls(
            snapshot=snapshot_provider(),
            binding=binding,
            local=local,
            peer=peer,
        )

    sdk = build_identity_bound_sdk(
        binding=binding,
        local=local,
        credential_bundle=credential_bundle,
        state_dir=state_dir,
        boot_id=boot_id,
        factory=sdk_factory,
        identity_proof_mode=identity_proof_mode,
        systemd_invocation_id=systemd_invocation_id,
        clock=clock,
        cached_identity_record=preserved_preflight,
    )
    try:
        cloud = build_cloud_runtime(
            binding,
            local_node_id,
            sdk.client,
            operation_journal=VMHACloudOperationJournal(
                state_dir / "accepted-cloud-operation.json"
            ),
            peer_binding_provider=live_peer_binding,
            state_dir=state_dir,
        )
        effective_monotonic_clock = monotonic_clock or clock
        data_plane_kwargs: dict[str, object] = {
            "state_path": state_dir / "data-plane.json",
            "guard_path": state_dir / "guard.json",
            "materialization_path": state_dir / "materialization.json",
            "configured_bgp_sessions": configured_sessions,
            "expected_bgp_policy_digest": binding.bgp_policy_digest,
            "expected_bgp_exports": expected_bgp_exports,
            "bgp_export_observation_required": bool(bgp_records),
            "runner": runner,
            "monotonic_clock": effective_monotonic_clock,
            "tunnel_cold_passive": bool(static_records),
        }
        if active_preparer is not None:
            data_plane_kwargs["active_preparer"] = active_preparer
        if origination_verifier is not None:
            data_plane_kwargs["origination_verifier"] = origination_verifier
        if blocked_preparer is not None:
            data_plane_kwargs["blocked_preparer"] = blocked_preparer
        if candidate_preparer is not None:
            data_plane_kwargs["candidate_preparer"] = candidate_preparer
        full_config = {
            "vm_ha": dict(config),
            "gateway": config.get("gateway", {}),
            "connections": config.get("connections", []),
            "defaults": config.get("defaults", {}),
        }

        from ...tunnel_state import collect_tunnel_state

        tunnels, _, interfaces = collect_tunnel_state(full_config, log=lambda _message: None)
        data_plane_kwargs["bgp_peer_routes"] = tuple(
            PeerRoute(
                peer=item["remote_inner_ip"],
                source=item["local_inner_ip"],
                interface=item["name"],
                if_id=item["if_id"],
            )
            for item in interfaces
            if item["mode"] == "bgp"
        )
        data_plane_kwargs["physical_interface"] = local.network_interface_name
        static_ids = {item["if_id"] for item in interfaces if item["mode"] == "static"}
        data_plane_kwargs["static_tunnel_names"] = tuple(
            tunnel["name"] for tunnel in tunnels if tunnel["if_id"] in static_ids
        )

        def reconcile_static(action: ControllerAction, candidate: bool) -> None:
            from .tunnel_runtime import reconcile_inactive_static
            from .tunnels import Authority

            def permitted(deadline: float) -> bool:
                with vm_ha_observation_budget(
                    seconds=deadline - time.monotonic(), clock=time.monotonic
                ):
                    observation = cloud.observe()
                try:
                    guard = json.loads((state_dir / "guard.json").read_text())
                    state = json.loads((state_dir / "data-plane.json").read_text())
                except (OSError, ValueError):
                    return False
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                forwarding = runner(
                    (DataPlaneCommandSet().sysctl, "-n", "net.ipv4.ip_forward"), min(3.0, remaining)
                )
                admitted = observation.local_attachment_exact(local_node_id)
                if not candidate:
                    admitted = admitted or observation.non_owner_attachment_exact(
                        local_node_id, peer.node_id
                    )
                return bool(
                    admitted
                    and observation.ownership_epoch == action.ownership_epoch
                    and action.target_node_id == local_node_id
                    and action.allocation_id == binding.shared_allocation_id
                    and action.generation_id == binding.generation_id
                    and isinstance(guard, dict)
                    and guard.get("schema") == "nebius-vpngw/vm-ha-status-v1"
                    and guard.get("guard_boot_id") == action.boot_id
                    and guard.get("data_plane_mode") in {"passive", "blocked", "originating"}
                    and isinstance(state, dict)
                    and state.get("schema") == "nebius-vpngw/vm-ha-data-plane-v1"
                    and state.get("boot_id") == action.boot_id
                    and state.get("mode") in {"passive", "blocked", "originating"}
                    and forwarding.returncode == 0
                    and forwarding.stdout.strip() == "0"
                    and time.monotonic() < deadline
                    and (
                        not candidate
                        or not action.takeover_fence_required
                        or observation.transfer_complete(local_node_id)
                    )
                )

            reconcile_inactive_static(
                full_config,
                state_dir,
                Authority(
                    binding.cluster_id,
                    local_node_id,
                    binding.shared_allocation_id,
                    action.ownership_epoch,
                    action.ownership_incarnation,
                    binding.generation_id,
                ),
                candidate=candidate,
                permitted=permitted,
                runner=runner,
            )

        if static_records and candidate_preparer is not None:
            data_plane_kwargs["inactive_static_reconciler"] = reconcile_static

        def protection_run(argv: list[str], **kwargs: Any) -> CommandResult:
            return runner(tuple(argv), min(float(kwargs.get("timeout", 5)), 5.0))

        data_plane_kwargs["destination_protection"] = DestinationProtection(
            state_dir / "destination-protection.json",
            cluster=binding.cluster_id,
            policies=connection_policies(full_config),
            local_prefixes=tuple(cast(dict, config.get("gateway", {})).get("local_prefixes", ())),
            run=protection_run,
        )
        data_plane_kwargs["underlay_verifier"] = lambda: underlay.ready(
            {
                "vm_ha": dict(config),
                **{key: config.get(key) for key in ("gateway", "connections", "defaults")},
            }
        )
        data_plane = data_plane_factory(
            **data_plane_kwargs,
        )
        backend = route_backend_factory(sdk.client)
        from ...routing_semantics import require as require_routing_admission

        routes = BoundRouteRuntime(
            binding=binding,
            local_node_id=local_node_id,
            cloud=cloud,
            data_plane=data_plane,
            backend=backend,
            store=RuntimeStateStore(state_dir),
            static_manifest_json=static_json,
            bgp_policy_json=bgp_json,
            expected_import_policy_digest=expected_import_policy_digest,
            clock=clock,
            admission=route_admission
            or (lambda: require_routing_admission(runtime_binding=binding.model_dump(mode="json"))),
        )
        peer_host, peer_port = _split_endpoint(peer.peer_endpoint)
        local_host, local_port = _split_endpoint(local.peer_endpoint)
        tls = MutualTLSConfig(
            snapshot_provider=snapshot_provider,
            server_hostname=peer.node_id,
        )
        exchange = PeerStateExchange(
            MutualTLSPeerTransport(
                tls,
                peer_host=peer_host,
                peer_port=peer_port,
                listen_host=local_host,
                listen_port=local_port,
                expected_peer_node_id=peer.node_id,
            ),
            cluster_id=binding.cluster_id,
            peer_node_id=peer.node_id,
            replay_store=replay_store,
            max_heartbeat_age_seconds=30.0,
            wall_clock=clock,
        )
        ports = VMHARuntimePorts(
            binding=binding,
            local=local,
            peer=peer,
            sdk=sdk,
            cloud=cloud,
            data_plane=data_plane,
            routes=routes,
            peer_runtime=BoundPeerRuntime(
                exchange,
                clock=effective_monotonic_clock,
                peer_node_id=peer.node_id,
                heartbeat_store=peer_heartbeat_store,
                evidence_tracker=PeerEvidenceTracker(
                    local_node_id=local.node_id,
                    peer_node_id=peer.node_id,
                    generation_id=binding.generation_id,
                    clock=effective_monotonic_clock,
                ),
            ),
            credential_bundle=credential_bundle,
            mtls_snapshot_provider=snapshot_provider,
            auto_healing_policy_provider=lambda: project_local_policy(
                AutoHealingPolicyStore(state_dir),
                cluster_id=binding.cluster_id,
                node_id=local.node_id,
                peer_node_id=peer.node_id,
                generation_id=binding.generation_id,
            ),
        )
        return ports
    except Exception:
        sdk.close()
        raise
