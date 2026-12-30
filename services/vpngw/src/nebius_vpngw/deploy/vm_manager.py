from __future__ import annotations

import base64
import gzip
import hashlib
import hmac
import importlib.resources as resources
import ipaddress
import json
import math
import os
import re
import subprocess
import sys
import textwrap
import time
import typing as t
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

import yaml

from .. import boot_policy, ingress_policy
from ..config_loader import GatewayGroupSpec
from ..nebius import compute_requests
from ..nebius.allocations import create_allocation_request
from ..nebius.auth import error_chain_has_cli_authentication_failure
from ..nebius.client import CliProfile, NebiusClient
from ..nebius.errors import FailureKind, NebiusIdentityError, NetworkResolutionError, failure_kind
from ..nebius.observations import (
    NetworkInterface,
    Observed,
    ObservedAllocation,
    ObservedDisk,
    ObservedInstance,
    ObservedNetwork,
    ObservedPool,
    ObservedRoute,
    ObservedRouteTable,
    ObservedSubnet,
)
from ..nebius.operations import (
    MissingCompletionInterface,
    OperationIdentityError,
    OperationOutcome,
    accepted_resource_id,
    operation_outcome,
    wait_for_terminal_outcome,
    wait_workstation,
)
from ..nebius.operations import operation_id as accepted_id
from ..nebius.pagination import NebiusPaginationError, listing_failure
from ..nebius.policy import WORKSTATION_EXACT_READ, WORKSTATION_READ, ReadPolicy
from ..nebius.prepared import PreparedRequest
from ..nebius.services import CloudServices
from ..nebius.vpc import (
    Scope,
)
from ..schema import (
    VMHAMigrationRouteBinding,
    VMHARole,
    VMHARouteTarget,
    VMHARuntimeBinding,
    VMHARuntimeNodeBinding,
)
from ..vm_ha_credentials import (
    VMHACredentialIdentity,
    VMHACredentialSet,
    credential_bindings_from_runtime,
    installed_vm_ha_credential_path,
)
from .apply_diagnostics import ProvisioningObservationChanged, SSHBootstrapConflict
from .ordinary_ssh_enrollment import (
    OrdinarySSHEnrollmentTarget,
    enroll_ordinary_ssh_host_key,
)
from .ssh_client_auth import (
    SSHClientAuth,
    operator_identity,
    require_bootstrap_public_key,
    resolve_ssh_client_auth,
)
from .ssh_policy import (
    VM_HA_SSH_HOST_KEY_PATH,
    SSHHostKeyEnrollment,
    SSHHostKeyRecovery,
    SSHTrustBinding,
    SSHTrustPolicy,
    TrustedSSHMemberImport,
    VMHASSHTrustScope,
    build_openssh_base_command,
    managed_ssh_trust_member,
    require_vm_ha_ssh_policy,
)
from .vm_diff import VMDiffAnalyzer, VMSpec
from .vm_ha_cloud import (
    VM_HA_EXACT_READ,
    AllocationOwner,
    allocation_observation,
    instance_cloud_state,
    operation_status_lookup_unsupported,
    vm_ha_request_kwargs,
    wait_vm_ha_operation,
)
from .vm_ha_identity import (
    LEGACY_VM_HA_SSH_HOST_KEY_PATH,
    PROVISIONING_MARKER_PREFIX,
    FormerVMHAEvidence,
    FormerVMHAProvenance,
    LegacyVMHAIdentity,
    classify_former_vm_ha_evidence,
    cloud_init_text,
    compute_provisioning_provenance,
    parse_provisioning_marker,
    recover_product_host_key,
    render_provisioning_marker,
    require_cloud_init_size,
    validate_provisioning_marker,
)
from .vm_ha_lifecycle import (
    REPLACEMENT_CYCLE_PATTERN,
    VMHALifecycleJournal,
    VMHALifecycleMember,
    VMHALifecycleSnapshot,
    VMHALifecycleState,
    VMHALifecycleStatus,
    VMHAMigrationTransaction,
    lifecycle_member_map,
    normalize_vm_ha_observation,
    vm_ha_activation_effect_is_host_only,
    vm_ha_effective_resource_bindings,
    vm_ha_missing_standby_disk_name_binding_key,
    vm_ha_missing_standby_replacement_effect,
    vm_ha_observation_changed_paths,
    vm_ha_passive_replacement_binding_key,
    vm_ha_passive_replacement_cycle_for_approval,
    vm_ha_passive_replacement_cycles,
    vm_ha_passive_replacement_effect,
    vm_ha_resource_binding_matches_observation,
)

if t.TYPE_CHECKING:
    from .vm_ha_cloud import VMHACloudAdapter


def _read_firewall_setup_script() -> str:
    script_path = Path(__file__).resolve().parents[1] / "systemd" / "setup-vpngw-firewall.sh"
    return script_path.read_text(encoding="utf-8")


def _read_esp4_preflight_script() -> str:
    script_path = Path(__file__).resolve().parents[1] / "systemd" / "nebius-vpngw-esp4-preflight.sh"
    return script_path.read_text(encoding="utf-8")


def _parse_ipv4_network(cidr: str) -> ipaddress.IPv4Network | None:
    """Parse a CIDR as IPv4 only.

    The gateway subnet flow is IPv4-only. `ipaddress.ip_network()` returns an
    IPv4/IPv6 union, so we narrow it explicitly for both runtime safety and
    static type-checkers.
    """
    try:
        network = ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        return None
    if isinstance(network, ipaddress.IPv4Network):
        return network
    return None


@dataclass
class VMProvisioningConfig:
    subnet_id: str | None
    num_nics: int
    platform: str
    preset: str | None
    boot_image: str
    disk_gb: int
    disk_type: str
    disk_block_bytes: int
    cloud_init: str
    security_group_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class PublicAllocationCandidate:
    """One stable subnet-bound allocation safe to offer in an interactive selector."""

    allocation_id: str
    name: str
    address: str
    resource_version: int
    assigned_instance_index: int | None = None
    assigned_nic_index: int | None = None


class VMProvisioningResult(dict[str, str]):
    """VM addresses plus the authoritative binding emitted only for explicit HA."""

    def __init__(
        self,
        vm_ips: dict[str, str],
        *,
        vm_ha_runtime_binding: VMHARuntimeBinding,
    ) -> None:
        super().__init__(vm_ips)
        self.vm_ha_runtime_binding = vm_ha_runtime_binding


def validate_vm_ha_shared_allocation(
    allocation: ObservedAllocation,
    *,
    expected_allocation_id: str,
    expected_name: str,
    expected_project_id: str,
    expected_subnet_id: str,
    expected_owner: tuple[str, str] | None,
) -> str:
    """Validate one shared allocation without using its name as authority."""

    allocation_id = allocation.id
    if not expected_allocation_id or allocation_id != expected_allocation_id:
        raise RuntimeError("VM-HA shared allocation identity does not match approval")
    if allocation.name != expected_name:
        raise RuntimeError("VM-HA shared allocation name is not canonical")
    if allocation.parent_id != expected_project_id:
        raise RuntimeError("VM-HA shared allocation parent project changed")
    if not allocation.private:
        raise RuntimeError("VM-HA shared allocation must be private and not public")
    if allocation.requested_subnet_id != expected_subnet_id:
        raise RuntimeError("VM-HA shared allocation subnet does not match the gateway")

    from .vm_ha_cloud import AllocationOwner, allocation_observation

    observed_owner = allocation_observation(allocation_id, allocation).owner
    required_owner = None if expected_owner is None else AllocationOwner(*expected_owner)
    if observed_owner != required_owner:
        raise RuntimeError("VM-HA shared allocation assignment does not match approval")
    return allocation_id


def _vm_ha_retained_route_rows(
    backend: t.Any,
    build_row: t.Callable[[ObservedRoute, str], dict[str, object]],
    *,
    retained_route_tables: t.Collection[str],
    observed_tables: t.Collection[str],
) -> list[dict[str, object]]:
    """Observe routes in retained tables that the current scope no longer selects.

    The route-scope removal guard can only refuse lingering managed routes it
    can see; a retained table whose subnet left local_prefixes is exactly the
    table the current targets never enumerate. A table the cloud no longer
    knows has nothing left to linger; every other failure stays fail-closed.
    The route listing is paged, so its typed NOT_FOUND arrives wrapped.
    """

    rows: list[dict[str, object]] = []
    for table in sorted(set(retained_route_tables) - set(observed_tables)):
        try:
            routes = backend._raw_routes(table)
        except Exception as error:
            if listing_failure(error) is FailureKind.NOT_FOUND:
                continue
            raise
        rows.extend(build_row(route, table) for route in routes)
    return rows


class VMManager:
    """Manage Nebius gateway VM lifecycle.

    This is a scaffold placeholder. Integrate with Nebius Python SDK when available.
    """

    def __init__(
        self,
        project_id: str | None,
        region: str | None,
        auth_token: str | None = None,
        tenant_id: str | None = None,
        region_id: str | None = None,
        ssh_policy: SSHTrustPolicy | None = None,
        management_key_path: Path | None = None,
        management_public_key: str | None = None,
        vm_ha_credentials: VMHACredentialSet | None = None,
    ) -> None:
        self.project_id = project_id
        self.region = region
        self.auth_token = auth_token
        self.tenant_id = tenant_id
        self.region_id = region_id
        self._ssh_policy = ssh_policy
        self._management_key_path = management_key_path
        self._management_public_key = management_public_key
        self._ssh_client_auth: SSHClientAuth | None = None
        self._vm_ha_credentials = vm_ha_credentials
        self.diff_analyzer = VMDiffAnalyzer()
        self._private_alloc_ids: dict[str, list[str]] = {}
        self._vm_ha_shared_allocation_id: str | None = None
        self._former_vm_ha_snapshot: dict[str, tuple[t.Any, str]] | None = None
        self._ordinary_ssh_preflight_snapshot: dict[str, tuple[t.Any, str]] | None = None
        self._ordinary_ssh_binding_assertions: dict[str, t.Callable[[], None]] = {}
        self._vm_ha_ssh_preflight_snapshot: dict[str, tuple[t.Any, str]] | None = None
        self._vm_ha_ssh_binding_assertions: dict[str, t.Callable[[], None]] = {}
        self._vm_ha_ssh_lifecycle_snapshot: VMHALifecycleSnapshot | None = None
        self._former_vm_ha_evidence: FormerVMHAEvidence | None = None
        self._former_vm_ha_candidate_provenance: FormerVMHAProvenance | None = None
        self._former_vm_ha_lifecycle: VMHALifecycleState | None = None
        self._vm_ha_route_targets: tuple[VMHARouteTarget, ...] | None = None
        self._vm_ha_journal: VMHALifecycleJournal | None = None
        self._vm_ha_effect_spec: GatewayGroupSpec | None = None
        self._vm_ha_effect_prefixes: list[str] | None = None
        self._vm_ha_accepted_resource_ids: dict[str, str] = {}
        self._reported_gateway_network_messages: set[str] = set()
        self._nebius_client: NebiusClient | None = None
        self._closed = False

    def _require_ssh_client_auth(self) -> SSHClientAuth | None:
        if operator_identity() is not None:
            return operator_identity()
        if not str(self._management_public_key or "").strip():
            return None
        if self._ssh_client_auth is None:
            self._ssh_client_auth = resolve_ssh_client_auth(
                self._management_public_key,
                explicit_private_key=self._management_key_path,
            )
        return self._ssh_client_auth

    @property
    def ssh_client_auth(self) -> SSHClientAuth | None:
        return self._require_ssh_client_auth()

    def __enter__(self) -> VMManager:
        if self._closed:
            raise RuntimeError("VMManager is closed")
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: t.Any,
    ) -> None:
        del exc_type, exc_value, traceback
        self.close()

    def close(self) -> None:
        """Close the owned Nebius SDK at most once without changing command outcome."""

        if self._closed:
            return
        self._closed = True
        nebius_client, self._nebius_client = self._nebius_client, None
        if nebius_client is None:
            return
        try:
            nebius_client.close()
        except Exception:
            try:
                sys.stderr.write("[VMManager] Warning: failed to close Nebius SDK resources.\n")
            except Exception:
                pass

    def _report_gateway_network_once(self, message: str) -> None:
        """Emit one network-resolution notice per manager."""

        if message in self._reported_gateway_network_messages:
            return
        self._reported_gateway_network_messages.add(message)
        print(message)

    @staticmethod
    def _existing_instances_message(count: int, *, recreate: bool) -> str:
        if count == 0:
            return "[VMManager] No existing VMs found"
        suffix = " for recreation" if recreate else ""
        return f"[VMManager] Found {count} existing VM(s){suffix}"

    def set_vm_ha_lifecycle_journal(self, journal: VMHALifecycleJournal) -> None:
        """Install the only durable authority for explicit VM-HA effects."""

        if self._vm_ha_journal is not None and self._vm_ha_journal is not journal:
            raise RuntimeError("VM-HA lifecycle journal cannot be rebound")
        self._vm_ha_journal = journal

    def set_ssh_policy(self, policy: SSHTrustPolicy) -> None:
        """Rebind SSH after an authorized Compute transition and recheck its new evidence."""

        policy.assert_current()
        self._ssh_policy = policy

    def _vm_ha_resource_binding(self, key: str) -> str | None:
        journal = self._vm_ha_journal
        if journal is None or journal.state.transaction is None:
            return None
        return vm_ha_effective_resource_bindings(
            dict(journal.state.transaction.resource_bindings)
        ).get(key)

    def _stable_vm_ha_effect_observation(self) -> dict[str, object]:
        spec = self._vm_ha_effect_spec
        if spec is None or spec.vm_ha is None:
            raise RuntimeError("VM-HA cloud effect has no bound observation scope")
        first = self.observe_vm_ha_migration_state(
            spec,
            self._vm_ha_effect_prefixes,
        )
        second = self.observe_vm_ha_migration_state(
            spec,
            self._vm_ha_effect_prefixes,
        )
        if first != second:
            raise RuntimeError("VM-HA cloud observation changed during stable reread")
        return first

    @staticmethod
    def _vm_ha_effect_member_index(effect: str, observation: t.Mapping[str, object]) -> int:
        matched = re.fullmatch(r"provision-(.+)-(?:compute|boot-disk)", effect)
        if matched is None:
            matched = re.fullmatch(
                r"provision-(.+)-eth[0-9]+-(?:public|primary)-allocation",
                effect,
            )
        members = observation.get("members")
        if not isinstance(members, list):
            raise RuntimeError("VM-HA cloud observation has no member set")
        name = matched.group(1) if matched is not None else ""
        if not name and effect.startswith(("replace-failed-", "replace-missing-")):
            candidate_names = [
                str(item.get("instance_name") or "") for item in members if isinstance(item, dict)
            ]
            replacement_actions = (
                "delete-compute",
                "delete-boot-disk",
                "create-compute",
                "create-boot-disk",
            )
            name_matches = [
                candidate
                for candidate in candidate_names
                if candidate
                and any(
                    re.fullmatch(
                        rf"replace-(?:failed|missing)-(?:{REPLACEMENT_CYCLE_PATTERN}-)?{re.escape(candidate)}-{action}",
                        effect,
                    )
                    for action in replacement_actions
                )
            ]
            if len(name_matches) == 1:
                name = name_matches[0]
        if not name:
            raise RuntimeError(f"VM-HA cloud effect {effect} has no member identity")
        matches = [
            index
            for index, item in enumerate(members)
            if isinstance(item, dict) and item.get("instance_name") == name
        ]
        if len(matches) != 1:
            raise RuntimeError(f"VM-HA cloud effect member {name} is not canonical")
        return matches[0]

    def _vm_ha_effect_permitted_paths(
        self,
        effect: str,
        observation: t.Mapping[str, object],
    ) -> tuple[str, ...]:
        """Return the exhaustive path-level mutation contract for one cloud effect."""

        if effect == "provision-shared-allocation":
            return tuple(
                sorted(
                    {
                        "/shared_allocation/allocation_id",
                        "/shared_allocation/owner",
                        "/shared_allocation/parent_id",
                        "/shared_allocation/present",
                        "/shared_allocation/private_subnet_id",
                        "/shared_allocation/public_shape_present",
                        "/shared_allocation/resource_revision",
                    }
                )
            )
        if effect == "attach-shared-allocation-active":
            members = observation.get("members")
            if not isinstance(members, list):
                raise RuntimeError("VM-HA cloud observation has no member set")
            spec = self._vm_ha_effect_spec
            if spec is None or spec.vm_ha is None:
                raise RuntimeError("VM-HA active effect has no bound specification")
            active_name = f"{spec.name}-{spec.vm_ha.active_instance_index}"
            active = [
                index
                for index, item in enumerate(members)
                if isinstance(item, dict) and item.get("instance_name") == active_name
            ]
            if len(active) != 1:
                raise RuntimeError("VM-HA active member observation is not canonical")
            prefix = f"/members/{active[0]}"
            return tuple(
                sorted(
                    {
                        f"{prefix}/aliases",
                        f"{prefix}/aliases/*",
                        f"{prefix}/compute_revision",
                        "/shared_allocation/owner",
                        "/shared_allocation/owner/*",
                        "/shared_allocation/resource_revision",
                    }
                )
            )
        if re.fullmatch(
            rf"(?:provision-.+|replace-(?:failed|missing)-(?:{REPLACEMENT_CYCLE_PATTERN}-)?.+-create)-compute",
            effect,
        ):
            index = self._vm_ha_effect_member_index(effect, observation)
            prefix = f"/members/{index}"
            return tuple(
                sorted(
                    {
                        f"{prefix}/aliases",
                        f"{prefix}/aliases/*",
                        f"{prefix}/boot_disk_id",
                        f"{prefix}/compute_id",
                        f"{prefix}/compute_revision",
                        f"{prefix}/network_interface_name",
                        f"{prefix}/parent_id",
                        f"{prefix}/present",
                        f"{prefix}/primary_allocation_id",
                        f"{prefix}/public_allocation_id",
                        f"{prefix}/public_ip",
                        f"{prefix}/state",
                        f"{prefix}/subnet_id",
                    }
                )
            )
        if (
            re.fullmatch(r"provision-.+-boot-disk", effect)
            or re.fullmatch(
                rf"replace-(?:failed|missing)-(?:{REPLACEMENT_CYCLE_PATTERN}-)?.+-(?:delete|create)-boot-disk",
                effect,
            )
            or re.fullmatch(
                r"provision-.+-eth[0-9]+-(?:public|primary)-allocation",
                effect,
            )
            or effect
            in {
                "construct-authoritative-runtime-binding",
                "resolve-authoritative-route-targets",
            }
        ):
            return ()
        if re.fullmatch(
            rf"replace-failed-(?:{REPLACEMENT_CYCLE_PATTERN}-)?.+-delete-compute", effect
        ):
            index = self._vm_ha_effect_member_index(effect, observation)
            prefix = f"/members/{index}"
            return tuple(
                sorted(
                    {
                        prefix,
                        f"{prefix}/*",
                        f"{prefix}/aliases/*",
                    }
                )
            )
        raise RuntimeError(f"VM-HA cloud effect {effect} is not registered")

    @staticmethod
    def _normalized_observation_string_set(
        observation: tuple[tuple[str, str], ...],
        path: str,
    ) -> frozenset[str]:
        values: list[str] = []
        for leaf_path, encoded in observation:
            if not re.fullmatch(rf"{re.escape(path)}/[0-9]+", leaf_path):
                continue
            value = json.loads(encoded)
            if not isinstance(value, str) or not value:
                raise RuntimeError("VM-HA alias observation is malformed")
            values.append(value)
        if len(values) != len(set(values)):
            raise RuntimeError("VM-HA alias observation contains duplicates")
        return frozenset(values)

    @staticmethod
    def _normalized_observation_value(
        observation: tuple[tuple[str, str], ...],
        path: str,
    ) -> object:
        values = [json.loads(encoded) for leaf_path, encoded in observation if leaf_path == path]
        if len(values) != 1:
            raise RuntimeError(f"VM-HA observation has no canonical value for {path}")
        return values[0]

    @staticmethod
    def _vm_ha_operation_request_name(effect: str) -> str:
        """Map the admitted lifecycle effect to its original mutation request."""
        if effect == "attach-shared-allocation-active":
            request_name = "UpdateInstanceRequest"
        elif re.fullmatch(r"(?:provision-.+|replace-(?:failed|missing)-.+-create)-compute", effect):
            request_name = "CreateInstanceRequest"
        elif re.fullmatch(r"replace-failed-.+-delete-compute", effect):
            request_name = "DeleteInstanceRequest"
        elif re.fullmatch(
            r"(?:provision-.+|replace-(?:failed|missing)-.+-create)-boot-disk", effect
        ):
            request_name = "CreateDiskRequest"
        elif re.fullmatch(r"replace-failed-.+-delete-boot-disk", effect):
            request_name = "DeleteDiskRequest"
        elif effect == "provision-shared-allocation" or re.fullmatch(
            r"provision-.+-eth[0-9]+-(?:public|primary)-allocation",
            effect,
        ):
            request_name = "CreateAllocationRequest"
        else:
            raise RuntimeError(f"VM-HA cloud effect {effect} has no operation service binding")
        return request_name

    def _validate_vm_ha_effect_postcondition(
        self,
        effect: str,
        observation: t.Mapping[str, object],
    ) -> None:
        journal = self._vm_ha_journal
        transaction = None if journal is None else journal.state.transaction
        guard = None if transaction is None else transaction.observation_guard
        if guard is None or guard.effect != effect:
            raise RuntimeError("VM-HA cloud effect lost its durable observation guard")
        if re.fullmatch(
            rf"replace-failed-(?:{REPLACEMENT_CYCLE_PATTERN}-)?.+-delete-compute", effect
        ):
            index = self._vm_ha_effect_member_index(effect, observation)
            members = observation.get("members")
            if not isinstance(members, list) or not isinstance(members[index], dict):
                raise RuntimeError("VM-HA Compute delete observation is malformed")
            prefix = f"/members/{index}"
            if self._normalized_observation_value(
                guard.pre_observation,
                f"{prefix}/present",
            ) is not True or members[index] != {
                "instance_name": members[index].get("instance_name"),
                "present": False,
            }:
                raise RuntimeError("VM-HA Compute delete footprint changed unexpectedly")
            return
        if re.fullmatch(
            rf"(?:provision-.+|replace-(?:failed|missing)-(?:{REPLACEMENT_CYCLE_PATTERN}-)?.+-create)-compute",
            effect,
        ):
            index = self._vm_ha_effect_member_index(effect, observation)
            members = observation.get("members")
            if not isinstance(members, list) or not isinstance(members[index], dict):
                raise RuntimeError("VM-HA Compute create observation is malformed")
            member = t.cast(dict[str, object], members[index])
            instance_name = str(member.get("instance_name") or "")
            prefix = f"/members/{index}"
            if (
                self._normalized_observation_value(
                    guard.pre_observation,
                    f"{prefix}/present",
                )
                is not False
            ):
                raise RuntimeError("VM-HA Compute create footprint did not begin absent")
            before_aliases = self._normalized_observation_string_set(
                guard.pre_observation,
                f"{prefix}/aliases",
            )
            raw_aliases = member.get("aliases")
            if not isinstance(raw_aliases, list) or any(
                not isinstance(alias, str) or not alias for alias in raw_aliases
            ):
                raise RuntimeError("VM-HA Compute create footprint has malformed aliases")
            aliases = frozenset(raw_aliases)
            if len(aliases) != len(raw_aliases):
                raise RuntimeError("VM-HA Compute create footprint has duplicate aliases")
            shared = observation.get("shared_allocation")
            if not isinstance(shared, dict):
                raise RuntimeError("VM-HA Compute create footprint has no shared allocation")
            expected_shared_id = self._vm_ha_resource_binding("shared-allocation-id")
            expected_disk = self._vm_ha_resource_binding(f"disk:{instance_name}")
            expected_primary = self._vm_ha_resource_binding(
                f"primary-allocation:{instance_name}:eth0"
            )
            expected_public = self._vm_ha_resource_binding(
                f"public-allocation:{instance_name}:eth0"
            )
            expected_subnet = str(shared.get("private_subnet_id") or "")
            if (
                not all(
                    (
                        expected_shared_id,
                        expected_disk,
                        expected_primary,
                        expected_public,
                        expected_subnet,
                    )
                )
                or shared.get("allocation_id") != expected_shared_id
            ):
                raise RuntimeError("VM-HA Compute create footprint lacks durable dependencies")
            expected = {
                "aliases": before_aliases,
                "boot_disk_id": expected_disk,
                "network_interface_name": "eth0",
                "parent_id": self.project_id or "",
                "present": True,
                "primary_allocation_id": expected_primary,
                "public_allocation_id": expected_public,
                "subnet_id": expected_subnet,
            }
            actual = {
                "aliases": aliases,
                "boot_disk_id": member.get("boot_disk_id"),
                "network_interface_name": member.get("network_interface_name"),
                "parent_id": member.get("parent_id"),
                "present": member.get("present"),
                "primary_allocation_id": member.get("primary_allocation_id"),
                "public_allocation_id": member.get("public_allocation_id"),
                "subnet_id": member.get("subnet_id"),
            }
            accepted_id = self._vm_ha_accepted_resource_ids.get(effect)
            if accepted_id and member.get("compute_id") != accepted_id:
                raise RuntimeError(
                    "VM-HA Compute create footprint differs from the accepted operation"
                )
            if actual != expected or any(
                not isinstance(member.get(key), str) or not member.get(key)
                for key in ("compute_id", "compute_revision")
            ):
                raise RuntimeError("VM-HA Compute create footprint changed unexpectedly")
            return
        if effect != "attach-shared-allocation-active":
            return
        members = observation.get("members")
        spec = self._vm_ha_effect_spec
        if not isinstance(members, list) or spec is None or spec.vm_ha is None:
            raise RuntimeError("VM-HA active member observation is malformed")
        shared = observation.get("shared_allocation")
        if not isinstance(shared, dict):
            raise RuntimeError("VM-HA shared allocation observation is malformed")
        raw_owner = shared.get("owner")
        allocation_id = self._vm_ha_resource_binding("shared-allocation-id")
        if isinstance(raw_owner, dict) and allocation_id:
            retained_owner = AllocationOwner(
                str(raw_owner.get("compute_id") or ""),
                str(raw_owner.get("network_interface_name") or ""),
            )
            if self._is_retained_vm_ha_owner(allocation_id, retained_owner):
                matching_indices = [
                    index
                    for index, member in enumerate(members)
                    if isinstance(member, dict)
                    and member.get("compute_id") == retained_owner.instance_id
                    and member.get("network_interface_name")
                    == retained_owner.network_interface_name
                ]
                if len(matching_indices) != 1:
                    raise RuntimeError("VM-HA retained owner observation is not canonical")
                retained_index = matching_indices[0]
                retained_member = members[retained_index]
                assert isinstance(retained_member, dict)
                raw_aliases = retained_member.get("aliases")
                if not isinstance(raw_aliases, list) or any(
                    not isinstance(alias, str) or not alias for alias in raw_aliases
                ):
                    raise RuntimeError("VM-HA retained owner aliases are malformed")
                after_aliases = frozenset(raw_aliases)
                before_aliases = self._normalized_observation_string_set(
                    guard.pre_observation,
                    f"/members/{retained_index}/aliases",
                )
                before_owner = AllocationOwner(
                    str(
                        self._normalized_observation_value(
                            guard.pre_observation,
                            "/shared_allocation/owner/compute_id",
                        )
                    ),
                    str(
                        self._normalized_observation_value(
                            guard.pre_observation,
                            "/shared_allocation/owner/network_interface_name",
                        )
                    ),
                )
                if (
                    len(after_aliases) != len(raw_aliases)
                    or allocation_id not in after_aliases
                    or after_aliases != before_aliases
                    or before_owner != retained_owner
                ):
                    raise RuntimeError("VM-HA retained owner changed during apply")
                return
        active_name = f"{spec.name}-{spec.vm_ha.active_instance_index}"
        matching_indices = [
            index
            for index, member in enumerate(members)
            if isinstance(member, dict) and member.get("instance_name") == active_name
        ]
        if len(matching_indices) != 1:
            raise RuntimeError("VM-HA active member observation is not canonical")
        index = matching_indices[0]
        if not isinstance(members[index], dict):
            raise RuntimeError("VM-HA active member observation is malformed")
        raw_aliases = members[index].get("aliases")
        if not isinstance(raw_aliases, list) or any(
            not isinstance(alias, str) or not alias for alias in raw_aliases
        ):
            raise RuntimeError("VM-HA active alias observation is malformed")
        after_aliases = frozenset(raw_aliases)
        if len(after_aliases) != len(raw_aliases):
            raise RuntimeError("VM-HA active alias observation contains duplicates")
        before_aliases = self._normalized_observation_string_set(
            guard.pre_observation,
            f"/members/{index}/aliases",
        )
        if not allocation_id:
            raise RuntimeError("VM-HA shared allocation identity is not durable")
        if after_aliases != before_aliases | {allocation_id}:
            raise RuntimeError("VM-HA shared-allocation attachment changed an unrelated alias")

    def _vm_ha_effect_has_accepted_operation(self, effect: str) -> bool:
        transaction = self._vm_ha_journal.state.transaction if self._vm_ha_journal else None
        return bool(
            transaction
            and transaction.accepted_cloud_operation_effect == effect
            and transaction.accepted_cloud_operation_id
        )

    def _begin_vm_ha_effect(
        self,
        effect: str,
        *,
        read_created: t.Callable[[CloudServices], str] | None = None,
        target_id: str | None = None,
        initial_bindings: t.Mapping[str, str] | None = None,
    ) -> str | None:
        journal = self._vm_ha_journal
        if journal is None:
            return None
        self._vm_ha_accepted_resource_ids.pop(effect, None)
        observation = self._stable_vm_ha_effect_observation()
        operation_id = journal.begin(
            effect,
            observation=observation,
            permitted_paths=self._vm_ha_effect_permitted_paths(effect, observation),
            initial_bindings=initial_bindings,
        )
        transaction = journal.state.transaction
        if (
            transaction is not None
            and transaction.pending_effect == effect
            and transaction.accepted_cloud_operation_id is None
            and transaction.checkpoint != f"keyed-{effect}"
            and effect not in {
                "resolve-authoritative-route-targets",
                "construct-authoritative-runtime-binding",
            }
        ):
            raise RuntimeError("VM-HA pending write lacks keyed dispatch evidence")
        if (
            transaction is not None
            and transaction.accepted_cloud_operation_effect == effect
            and transaction.accepted_cloud_operation_id is not None
        ):
            client = self._get_client()
            if client is None:
                raise RuntimeError("VM-HA accepted cloud operation cannot be resumed")

            request_name = self._vm_ha_operation_request_name(effect)
            try:
                reference = client.operations.ref(
                    request_name, transaction.accepted_cloud_operation_id
                )
                accepted = reference.poll_once(VM_HA_EXACT_READ)
            except Exception as error:
                if not operation_status_lookup_unsupported(error):
                    raise
                if target_id:
                    # Successful resource readback alone cannot settle an accepted write.
                    identifier = target_id
                    history_context = (
                        "Disk operation history"
                        if request_name == "DeleteDiskRequest"
                        else "Compute operation history"
                    )
                elif request_name == "CreateInstanceRequest":
                    index = self._vm_ha_effect_member_index(effect, observation)
                    members = t.cast(list[dict[str, object]], observation["members"])
                    compute_id = members[index].get("compute_id")
                    if not isinstance(compute_id, str) or not compute_id:
                        raise RuntimeError(
                            "Compute operation history needs a visible member"
                        ) from None
                    identifier = compute_id
                    history_context = "Compute operation history"
                elif read_created is not None and request_name in {
                    "CreateDiskRequest",
                    "CreateAllocationRequest",
                }:
                    identifier = read_created(client)
                    history_context = (
                        "Disk operation history"
                        if request_name == "CreateDiskRequest"
                        else "Allocation operation history"
                    )
                else:
                    raise
                records = client.operations.for_resource(request_name).list_for_resource(
                    identifier,
                    page_size=100,
                    context=history_context,
                    request_kwargs=vm_ha_request_kwargs,
                )
                matches = [
                    record
                    for record in records
                    if record.id == transaction.accepted_cloud_operation_id
                ]
                if (
                    len(matches) != 1
                    or matches[0].status_code != 0
                    or any(record.resource_id != identifier for record in records)
                ):
                    action = "operation" if target_id else "creation"
                    raise RuntimeError(
                        f"{history_context} cannot prove the accepted {action}"
                    ) from None
                if read_created is not None and read_created(client) != identifier:
                    raise RuntimeError(f"{history_context} target changed identity") from None
                self._vm_ha_accepted_resource_ids[effect] = identifier
            else:
                self._settle_vm_ha_operation(effect, accepted, target_id=target_id)
        return operation_id

    def _vm_ha_creation_identity(self, effect: str, key: str) -> str | None:
        """A settled create is read back by ID, even before the binding is committed."""
        bound = self._vm_ha_resource_binding(key)
        accepted = self._vm_ha_accepted_resource_ids.get(effect)
        if bound and accepted and bound != accepted:
            raise RuntimeError("VM-HA accepted resource differs from its approved binding")
        return accepted or bound

    def _complete_vm_ha_effect(
        self,
        effect: str,
        *,
        resource_updates: t.Mapping[str, str] | None = None,
    ) -> None:
        journal = self._vm_ha_journal
        if journal is None:
            return
        transaction = journal.state.transaction
        if transaction is not None and effect in transaction.completed_effects:
            journal.complete(effect, resource_updates=resource_updates)
            return
        observation = self._stable_vm_ha_effect_observation()
        self._validate_vm_ha_effect_postcondition(effect, observation)
        journal.complete(
            effect,
            resource_updates=resource_updates,
            observation=observation,
        )

    @staticmethod
    def _idempotency_kwargs(operation_id: str | None) -> dict[str, object]:
        if not operation_id:
            return {}
        return {"metadata": (("x-idempotency-key", operation_id),)}

    @staticmethod
    def _canonical_observation_digest(value: object) -> str:
        encoded = json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode()
        return hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def _observation_resource_bindings(
        observation: t.Mapping[str, object],
    ) -> dict[str, str]:
        bindings: dict[str, str] = {}
        raw_members = observation.get("members", [])
        if not isinstance(raw_members, list):
            raise RuntimeError("VM-HA authoritative member observation is malformed")
        for raw_member in raw_members:
            if not isinstance(raw_member, dict) or not raw_member.get("present"):
                continue
            name = str(raw_member.get("instance_name") or "")
            nic = str(raw_member.get("network_interface_name") or "")
            for source, key in (
                ("compute_id", f"compute:{name}"),
                ("boot_disk_id", f"disk:{name}"),
                ("primary_allocation_id", f"primary-allocation:{name}:{nic}"),
                ("public_allocation_id", f"public-allocation:{name}:{nic}"),
            ):
                value = str(raw_member.get(source) or "")
                if value:
                    bindings[key] = value
        shared = observation.get("shared_allocation")
        if isinstance(shared, dict) and shared.get("present"):
            allocation_id = str(shared.get("allocation_id") or "")
            if allocation_id:
                bindings["shared-allocation-id"] = allocation_id
            owner = shared.get("owner")
            if isinstance(owner, dict):
                compute_id = str(owner.get("compute_id") or "")
                nic = str(owner.get("network_interface_name") or "")
                if compute_id and nic:
                    bindings["shared-allocation-owner-compute"] = compute_id
                    bindings["shared-allocation-owner-nic"] = nic
        bindings["route-targets-digest"] = VMManager._canonical_observation_digest(
            observation.get("route_targets", [])
        )
        return bindings

    def _verify_vm_ha_transaction_preconditions(
        self,
        spec: GatewayGroupSpec,
        local_prefixes: list[str] | None,
    ) -> None:
        journal = self._vm_ha_journal
        if journal is None or journal.state.transaction is None:
            raise RuntimeError("VM-HA mutation has no durable transaction")
        observation = self.observe_vm_ha_migration_state(spec, local_prefixes)
        transaction = journal.state.transaction
        normalized = normalize_vm_ha_observation(observation)
        partial_tables = False
        if transaction.pending_effect is None:
            if transaction.observation and normalized != transaction.observation:
                from .ha_enforced_preparation import churn as preparation_churn
                from .ha_enforced_preparation import reconcile as reconcile_preparation
                from .ha_enforced_resume import admit

                changed = vm_ha_observation_changed_paths(transaction.observation, normalized)
                # The allocation revision that receipt-owned preparation
                # advances, or (preparing or prepared) the live owner's BGP
                # route churn with it: record the exact successor observation
                # so the next admission, a rerun's included, compares against
                # it. Any other drift is left to the unchanged checks below.
                if changed == frozenset(
                    {"/shared_allocation/resource_revision"}
                ) or preparation_churn(journal.state, observation):
                    partial_tables = reconcile_preparation(self, observation)
                    transaction = journal.state.transaction
                    assert transaction is not None
                if not partial_tables:
                    partial_tables = admit(journal.state, observation)
                if not partial_tables:
                    raise ProvisioningObservationChanged(
                        "VM-HA trusted cloud state changed before mutation"
                    )
        else:
            if transaction.observation_guard is None:
                raise RuntimeError("VM-HA non-cloud effect cannot resume through provisioning")
            try:
                journal.state.begin_effect(
                    transaction.pending_effect,
                    observation=observation,
                )
            except ValueError as error:
                raise RuntimeError(
                    f"VM-HA pending effect observed unrelated cloud drift: {error}"
                ) from error
        cloud_effects = set(transaction.completed_effects) - {"prepare-service-account"}
        if (
            not cloud_effects
            and transaction.pending_effect is None
            and not transaction.observation
            and (
                self._canonical_observation_digest(observation) != transaction.current_state_digest
            )
        ):
            raise RuntimeError("VM-HA approved current state changed before mutation")
        observed_bindings = self._observation_resource_bindings(observation)
        if self._vm_ha_credentials is not None:
            observed_bindings.update(self._vm_ha_credentials.resource_bindings())
        expected_bindings = vm_ha_effective_resource_bindings(dict(transaction.resource_bindings))
        for key, value in expected_bindings.items():
            if partial_tables and key == "route-targets-digest":
                continue
            if not vm_ha_resource_binding_matches_observation(
                key,
                value,
                observed=observed_bindings,
                expected=expected_bindings,
            ):
                raise RuntimeError(f"VM-HA transaction resource identity drifted: {key}")

        state = journal.state
        if state.status not in {
            VMHALifecycleStatus.ACTIVATING,
            VMHALifecycleStatus.ACTIVE,
        }:
            return
        raw_members = observation.get("members", [])
        if not isinstance(raw_members, list):
            raise RuntimeError("VM-HA authoritative member observation is malformed")
        observed_members = {
            str(item.get("instance_name")): item
            for item in raw_members
            if isinstance(item, dict) and item.get("present")
        }
        for member in state.members:
            current = observed_members.get(member.instance_name)
            if current is None or {
                "aliases": tuple(sorted(str(value) for value in current.get("aliases", []))),
                "compute_id": str(current.get("compute_id") or ""),
                "compute_revision": str(current.get("compute_revision") or ""),
                "disk_id": str(current.get("boot_disk_id") or ""),
                "network_interface_name": str(current.get("network_interface_name") or ""),
                "primary_allocation_id": str(current.get("primary_allocation_id") or ""),
                "public_allocation_id": str(current.get("public_allocation_id") or ""),
                "public_ip": str(current.get("public_ip") or ""),
                "subnet_id": str(current.get("subnet_id") or ""),
            } != {
                "aliases": member.alias_allocation_ids,
                "compute_id": member.compute_id,
                "compute_revision": member.compute_revision,
                "disk_id": member.disk_id,
                "network_interface_name": member.network_interface_name,
                "primary_allocation_id": member.primary_allocation_id,
                "public_allocation_id": member.public_allocation_id,
                "public_ip": member.public_ip,
                "subnet_id": member.network_interface_subnet_id,
            }:
                raise RuntimeError(
                    f"VM-HA lifecycle member identity drifted: {member.instance_name}"
                )

    @staticmethod
    def _is_vm_ha_activation_effect(effect: str | None) -> bool:
        return effect is not None and (
            vm_ha_activation_effect_is_host_only(effect)
            # Rolling transfer and restoration are controller-owned cloud
            # transitions; the rolling executor reconciles their outcome on
            # resume, so the activation view may be rebuilt under them.
            or effect.startswith(("rolling-transfer-", "rolling-restore-"))
        )

    @staticmethod
    def _without_route_observation(
        observation: tuple[tuple[str, str], ...],
    ) -> tuple[tuple[str, str], ...]:
        route_effect_paths = {
            "/shared_allocation/resource_revision",
        }
        return tuple(
            item
            for item in observation
            if not item[0].startswith("/routes") and item[0] not in route_effect_paths
        )

    @staticmethod
    def _without_route_revisions(
        observation: tuple[tuple[str, str], ...],
    ) -> tuple[tuple[str, str], ...]:
        """Remove only mutable revisions while retaining exact route identity."""

        return tuple(
            item for item in observation if re.fullmatch(r"/routes/\d+/revision", item[0]) is None
        )

    @staticmethod
    def _serialized_route_targets(
        targets: tuple[VMHARouteTarget, ...],
    ) -> tuple[str, ...]:
        return tuple(
            sorted(
                json.dumps(
                    target.model_dump(mode="json"),
                    sort_keys=True,
                    separators=(",", ":"),
                )
                for target in targets
            )
        )

    def resume_vm_ha_activation(
        self,
        spec: GatewayGroupSpec,
        local_prefixes: list[str] | None,
    ) -> VMProvisioningResult:
        """Rebuild a bound activation view without replaying provisioning effects."""

        journal = self._vm_ha_journal
        if (
            journal is None
            or journal.state.record_version != 4
            or journal.state.status is not VMHALifecycleStatus.ACTIVATING
            or journal.state.transaction is None
        ):
            raise RuntimeError("VM-HA activation resume requires an exact v4 checkpoint")
        state = journal.state
        transaction = t.cast(VMHAMigrationTransaction, state.transaction)
        assert transaction is not None
        if transaction.pending_effect is not None and not self._is_vm_ha_activation_effect(
            transaction.pending_effect
        ):
            raise RuntimeError("VM-HA activation has an unknown pending effect")
        if transaction.pending_effect is not None and transaction.observation_guard is not None:
            raise RuntimeError("VM-HA activation effect unexpectedly carries a cloud guard")

        try:
            route_targets = tuple(
                sorted(
                    (
                        VMHARouteTarget.model_validate(json.loads(value))
                        for value in state.route_targets
                    ),
                    key=lambda target: (
                        target.project_id,
                        target.network_id,
                        target.workload_subnet_id,
                        target.route_table_id,
                    ),
                )
            )
        except (TypeError, ValueError, json.JSONDecodeError) as error:
            raise RuntimeError("VM-HA lifecycle route targets are malformed") from error
        self._vm_ha_shared_allocation_id = state.allocation_id
        self._vm_ha_route_targets = route_targets
        self._vm_ha_effect_spec = spec
        self._vm_ha_effect_prefixes = local_prefixes

        before = self.observe_vm_ha_migration_state(spec, local_prefixes)
        normalized = normalize_vm_ha_observation(before)
        route_effect = "verify-active-forwarding-and-routes"
        route_changes_authorized = bool(
            transaction.pending_effect == route_effect
            or route_effect in transaction.completed_effects
        )
        partial_tables = False
        if route_changes_authorized:
            current_non_route = self._without_route_observation(normalized)
            trusted_non_route = self._without_route_observation(transaction.observation)
            if current_non_route != trusted_non_route:
                changed_paths = ", ".join(
                    sorted(
                        vm_ha_observation_changed_paths(
                            trusted_non_route,
                            current_non_route,
                        )
                    )
                )
                raise RuntimeError(
                    f"VM-HA non-route cloud state changed during activation: {changed_paths}"
                )
        elif normalized != transaction.observation:
            current_without_revisions = self._without_route_revisions(normalized)
            trusted_without_revisions = self._without_route_revisions(transaction.observation)
            if current_without_revisions != trusted_without_revisions:
                from .ha_enforced_preparation import churn as preparation_churn
                from .ha_enforced_preparation import reconcile as reconcile_preparation
                from .ha_enforced_resume import admit

                changed = vm_ha_observation_changed_paths(transaction.observation, normalized)
                # As in ``_verify_vm_ha_transaction_preconditions``.
                if changed == frozenset(
                    {"/shared_allocation/resource_revision"}
                ) or preparation_churn(state, before):
                    partial_tables = reconcile_preparation(self, before)
                    state = journal.state
                    transaction = t.cast(VMHAMigrationTransaction, state.transaction)
                    assert transaction is not None
                from .rolling_upgrade import rolling_drift_window

                tolerated_rolling_drift = False
                if not partial_tables and rolling_drift_window(state):
                    # A rolling release transition hands the cutover and the
                    # standby restoration to the member controllers, and its
                    # effects never refresh the trusted observation: ownership,
                    # member power states, aliases and managed routes may
                    # legitimately differ on any resume of a marker-bearing
                    # transaction. Tolerate exactly that surface; under the
                    # disclosed coordinated tail the fenced pair keeps the
                    # strict comparison, and the rolling executor independently
                    # re-verifies ownership and member health.
                    import fnmatch as _fnmatch

                    controller_owned = (
                        "/shared_allocation/*",
                        "/members/*",
                        "/routes*",
                    )
                    tolerated_rolling_drift = all(
                        any(_fnmatch.fnmatchcase(path, glob) for glob in controller_owned)
                        for path in changed
                    )
                if not partial_tables and not tolerated_rolling_drift:
                    partial_tables = admit(state, before)
                if not partial_tables and not tolerated_rolling_drift:
                    raise RuntimeError("VM-HA cloud state changed before route activation")

        observed_bindings = self._observation_resource_bindings(before)
        if self._vm_ha_credentials is not None:
            observed_bindings.update(self._vm_ha_credentials.resource_bindings())
        from .rolling_upgrade import activation_bindings

        try:
            expected, rolling_owner = activation_bindings(
                state, before, vm_ha_effective_resource_bindings(dict(transaction.resource_bindings))
            )
        except ValueError as error:
            raise RuntimeError("VM-HA rolling transfer ownership is unverified") from error
        for key, value in expected.items():
            if key == "route-runtime-id" or partial_tables and key == "route-targets-digest":
                continue
            if observed_bindings.get(key) != value:
                raise RuntimeError(f"VM-HA activation resource identity drifted: {key}")

        client = self._get_client()
        if client is None:
            raise RuntimeError("VM-HA activation resume requires the Nebius SDK")
        binding = self._build_vm_ha_runtime_binding(client, spec, rolling_owner=rolling_owner)
        if (
            binding.cluster_id != state.cluster_id
            or binding.shared_allocation_id != state.allocation_id
            or binding.route_runtime_id != state.route_runtime_id
            or self._serialized_route_targets(binding.route_targets) != state.route_targets
        ):
            raise RuntimeError("VM-HA activation runtime binding changed")
        bound_nodes = {node.node_id: node for node in binding.nodes}
        for member in state.members:
            node = bound_nodes.get(member.node_id)
            if (
                node is None
                or node.compute_id != member.compute_id
                or node.network_interface_name != member.network_interface_name
                or node.role.value != member.role
            ):
                raise RuntimeError(
                    f"VM-HA activation member binding changed: {member.instance_name}"
                )
        after = self.observe_vm_ha_migration_state(spec, local_prefixes)
        if normalize_vm_ha_observation(after) != normalized:
            raise RuntimeError("VM-HA cloud state changed during activation resume")
        return VMProvisioningResult(
            {member.instance_name: member.public_ip for member in state.members},
            vm_ha_runtime_binding=binding,
        )

    def get_ha_instance(self, instance_id: str, *, retain_source: bool = False) -> ObservedInstance:
        """Read one Compute instance without permissive provisioning fallback.

        ``retain_source`` keeps the exact read for a same-read Compute update.
        """
        client = self._get_client()
        if client is None:
            raise RuntimeError("Nebius SDK client is unavailable for VM-HA fencing")
        return client.compute.get_instance(
            instance_id=instance_id, policy=VM_HA_EXACT_READ, retain_source=retain_source
        )

    def _require_ha_compute_absent(self, instance_id: str) -> None:
        """Accept absence only from the typed lifecycle-bound Compute lookup."""

        try:
            self.get_ha_instance(instance_id)
        except Exception as error:
            if failure_kind(error) is FailureKind.NOT_FOUND:
                return
            raise RuntimeError(
                "VM-HA missing standby Compute identity could not be classified"
            ) from error
        raise RuntimeError("VM-HA lifecycle-bound standby Compute still exists")

    def _get_ha_instance_by_name(self, client: CloudServices, name: str) -> ObservedInstance:
        """Resolve one HA Compute identity without treating SDK errors as absence."""
        if not self.project_id:
            raise RuntimeError("VM-HA Compute lookup requires a project ID")
        try:
            instance = client.compute.get_instance_by_name(
                project_id=self.project_id,
                name=name,
                policy=VM_HA_EXACT_READ,
                allow_absence=False,
            )
        except NebiusIdentityError:
            raise RuntimeError(f"VM-HA Compute {name} returned an inexact identity") from None

        if instance is None:
            raise RuntimeError(f"VM-HA Compute {name} returned an inexact identity")
        instance_id = instance.id
        try:
            authoritative = self.get_ha_instance(instance_id)
        except NebiusIdentityError:
            raise RuntimeError(f"VM-HA Compute {name} changed identity during re-read") from None
        if (
            self._resource_id(authoritative) != instance_id
            or authoritative.name != name
            or authoritative.parent_id != self.project_id
        ):
            raise RuntimeError(f"VM-HA Compute {name} changed identity during re-read")
        return authoritative

    def _get_ha_disk_by_name(self, client: CloudServices, name: str) -> ObservedDisk | None:
        """Resolve one HA disk, treating only typed NOT_FOUND as absence."""

        if not self.project_id:
            raise RuntimeError("VM-HA disk lookup requires a project ID")
        try:
            return client.compute.get_disk_by_name(
                project_id=self.project_id, name=name, policy=VM_HA_EXACT_READ
            )
        except NebiusIdentityError:
            raise RuntimeError(f"VM-HA disk {name} returned an inexact identity") from None
        except Exception as error:
            raise RuntimeError(f"VM-HA disk {name} could not be classified") from error

    def _require_retained_allocation(
        self,
        cloud: CloudServices,
        allocation_id: str,
        *,
        require_detached: bool,
        expected_owner: AllocationOwner | None = None,
    ) -> ObservedAllocation:
        """Reread one exact retained allocation without name-based adoption."""

        if require_detached and expected_owner is not None:
            raise ValueError("VM-HA retained allocation owner requirement is ambiguous")

        try:
            allocation = cloud.vpc.get_allocation(
                allocation_id=allocation_id, policy=VM_HA_EXACT_READ
            )
        except NebiusIdentityError:
            raise RuntimeError("VM-HA retained allocation identity changed") from None
        except Exception as error:
            raise RuntimeError(
                "VM-HA retained allocation disappeared during passive replacement"
            ) from error
        if allocation.parent_id and allocation.parent_id != (self.project_id or ""):
            raise RuntimeError("VM-HA retained allocation parent project changed")
        if expected_owner is not None:
            from .vm_ha_cloud import allocation_observation

            if allocation_observation(allocation_id, allocation).owner != expected_owner:
                raise RuntimeError(
                    "VM-HA retained allocation is not attached to the accepted Compute"
                )
        elif require_detached and self._allocation_is_attached(allocation):
            raise RuntimeError("VM-HA retained allocation did not detach from the retired passive")
        return allocation

    def stop_ha_instance(
        self,
        instance_id: str,
        operation_id: str | None = None,
    ) -> None:
        """Request a Compute stop without accepting scaffold-mode success."""
        client = self._get_client()
        if client is None:
            raise RuntimeError("Nebius SDK client is unavailable for VM-HA fencing")

        operation = client.operations.submit(
            compute_requests.stop_instance(instance_id),
            **vm_ha_request_kwargs(operation_id),
        )
        self._sync_vm_ha_operation(operation)

    def get_ha_allocation(self, allocation_id: str) -> ObservedAllocation:
        """Read one allocation without converting access failure into absence."""
        client = self._get_client()
        if client is None:
            raise RuntimeError("Nebius SDK client is unavailable for VM-HA fencing")
        return client.vpc.get_allocation(allocation_id=allocation_id, policy=VM_HA_EXACT_READ)

    def set_ha_private_alias(
        self,
        instance_id: str,
        network_interface_name: str,
        allocation_id: str,
        present: bool,
        operation_id: str | None = None,
    ) -> None:
        """Idempotently add or remove one exact secondary alias on one NIC."""
        client = self._get_client()
        if client is None:
            raise RuntimeError("Nebius SDK client is unavailable for VM-HA fencing")

        from .vm_ha_cloud import network_interface_alias_allocation_ids

        instance = self.get_ha_instance(instance_id, retain_source=True)
        if instance.resource_version <= 0:
            raise RuntimeError(
                f"Compute instance {instance_id} has no positive resource-version precondition"
            )

        matching = [
            interface
            for interface in instance.interfaces
            if interface.name == network_interface_name
        ]
        if len(matching) != 1:
            raise RuntimeError(
                f"Compute instance {instance_id} must have exactly one NIC named "
                f"{network_interface_name}; found {len(matching)}"
            )

        current_ids = network_interface_alias_allocation_ids(
            matching[0],
            description=f"Compute instance {instance_id} NIC {network_interface_name}",
        )
        if (allocation_id in current_ids) is present:
            return

        desired_ids = (
            (*current_ids, allocation_id)
            if present
            else tuple(current_id for current_id in current_ids if current_id != allocation_id)
        )
        operation = client.operations.submit(
            compute_requests.set_interface_aliases(instance, network_interface_name, desired_ids),
            **vm_ha_request_kwargs(operation_id),
        )
        self._sync_vm_ha_operation(operation, target_id=instance_id)

    def vm_ha_cloud_adapter(
        self,
        *,
        attempts: int = 10,
        poll_interval: float = 1.0,
        sleeper: t.Callable[[float], None] = time.sleep,
    ) -> VMHACloudAdapter:
        """Build the strict policy-facing adapter over the SDK translations."""
        from .vm_ha_cloud import VMHACloudAdapter

        return VMHACloudAdapter(
            instance_reader=self.get_ha_instance,
            instance_stopper=self.stop_ha_instance,
            allocation_reader=self.get_ha_allocation,
            alias_allocation_setter=self.set_ha_private_alias,
            attempts=attempts,
            poll_interval=poll_interval,
            sleeper=sleeper,
        )

    def _vm_ha_migration_route_bindings(
        self,
        spec: GatewayGroupSpec,
        route_targets: tuple[VMHARouteTarget, ...],
        shared_allocation_id: str,
    ) -> tuple[VMHAMigrationRouteBinding, ...]:
        """Recover exact approval-bound routes from the v4 journal.

        A later apply observes routes after ordinary-to-HA migration, when their
        next hop is already the shared allocation.  Carry those exact records to
        both members so either node can independently materialize the same
        durable route authority after exact cloud reproof.
        """

        journal = self._vm_ha_journal
        transaction = None if journal is None else journal.state.transaction
        if spec.vm_ha is None or transaction is None or not transaction.observation:
            return ()

        active_index = spec.vm_ha.active_instance_index
        member_path = f"/members/{active_index}"
        expected_instance_name = f"{spec.name}-{active_index}"
        observed_instance_name = self._normalized_observation_value(
            transaction.observation,
            f"{member_path}/instance_name",
        )
        primary_allocation_id = self._normalized_observation_value(
            transaction.observation,
            f"{member_path}/primary_allocation_id",
        )
        if (
            observed_instance_name != expected_instance_name
            or not isinstance(primary_allocation_id, str)
            or not primary_allocation_id
        ):
            raise RuntimeError("VM-HA approved active primary allocation is malformed")

        targets_by_table = {target.route_table_id: target for target in route_targets}
        from .ordinary_route_migration import matches, persisted

        if not self.project_id:
            raise RuntimeError("VM-HA migration route authority requires an exact project")
        ordinary_receipts = persisted(
            dict(transaction.resource_bindings), self.project_id, spec.name, expected_instance_name
        )
        from .ha_enforced_rebind import created_route_bindings

        created_routes = created_route_bindings(transaction)
        route_indexes = sorted(
            {
                int(matched.group(1))
                for path, _value in transaction.observation
                if (matched := re.fullmatch(r"/routes/([0-9]+)/route_id", path)) is not None
            }
        )
        bindings: list[VMHAMigrationRouteBinding] = []
        for index in route_indexes:
            base = f"/routes/{index}"
            values = {
                field: self._normalized_observation_value(
                    transaction.observation,
                    f"{base}/{field}",
                )
                for field in (
                    "allocation_id",
                    "name",
                    "prefix",
                    "revision",
                    "route_id",
                    "route_table_id",
                )
            }
            if any(not isinstance(value, str) for value in values.values()):
                raise RuntimeError("VM-HA approved route observation is malformed")
            string_values = t.cast(dict[str, str], values)
            created = created_routes.get(string_values["route_id"])
            if created is not None:
                if any(string_values[field] != value for field, value in created.items()):
                    raise RuntimeError("VM-HA cutover-created route changed its approved identity")
                continue
            if string_values["allocation_id"] not in {
                primary_allocation_id,
                shared_allocation_id,
            }:
                continue
            prefix = string_values["prefix"]
            route_target = targets_by_table.get(string_values["route_table_id"])
            if route_target is None:
                from .ha_enforced_rebind import PLAN_KEY
                from .ha_enforced_tables import validate_ordinary_authority

                raw = dict(transaction.resource_bindings).get(PLAN_KEY)
                approved = json.loads(raw) if raw else None
                if approved and string_values["route_id"] in approved["ordinary_sources"]:
                    validate_ordinary_authority(approved, dict(transaction.resource_bindings))
                    # The private-table receipt creates a canonical HA-owned
                    # successor. Never fabricate a migration receipt for its
                    # different resource identity.
                    continue
                raise RuntimeError("VM-HA approved migration route target is undeclared")
            legacy_name = f"vpngw-{prefix.replace('/', '-')}"[:63]
            if string_values["allocation_id"] == primary_allocation_id:
                if string_values["name"] != legacy_name:
                    receipt = ordinary_receipts.get(string_values["route_id"])
                    if receipt is None:
                        continue
                    snapshot_digest = self._normalized_observation_value(
                        transaction.observation, f"{base}/snapshot_sha256"
                    )
                    if not matches(
                        receipt,
                        string_values,
                        snapshot_digest if isinstance(snapshot_digest, str) else None,
                    ):
                        continue
            elif string_values["name"] not in self._vm_ha_managed_route_names(
                cluster_id=spec.vm_ha.cluster_id,
                route_target=route_target,
                prefix=prefix,
                allocation_id=shared_allocation_id,
            ):
                continue
            try:
                bindings.append(
                    VMHAMigrationRouteBinding(
                        route_id=string_values["route_id"],
                        name=string_values["name"],
                        prefix=prefix,
                        allocation_id=string_values["allocation_id"],
                        resource_revision=string_values["revision"],
                        route_target=route_target,
                    )
                )
            except ValueError as error:
                raise RuntimeError("VM-HA approved migration route is malformed") from error
        return tuple(
            sorted(
                bindings,
                key=lambda route: (
                    route.route_target.route_table_id,
                    route.prefix,
                    route.route_id,
                ),
            )
        )

    @staticmethod
    def _vm_ha_managed_route_names(
        *,
        cluster_id: str,
        route_target: VMHARouteTarget,
        prefix: str,
        allocation_id: str,
    ) -> frozenset[str]:
        """Return exact canonical static/BGP names for one managed route identity."""

        names: set[str] = set()
        for route_kind in ("bgp", "static", "enforced"):
            identity = (
                f"{cluster_id}:{route_target.route_table_id}:{prefix}:{route_kind}:{allocation_id}"
            )
            names.add(f"vpngw-ha-{hashlib.sha256(identity.encode()).hexdigest()[:24]}")
        return frozenset(names)

    def _build_vm_ha_runtime_binding(
        self,
        client: CloudServices,
        spec: GatewayGroupSpec,
        *,
        rolling_owner: VMHALifecycleMember | None = None,
    ) -> VMHARuntimeBinding:
        vm_ha = spec.vm_ha
        allocation_id = self._vm_ha_shared_allocation_id
        route_targets = self._vm_ha_route_targets
        if vm_ha is None or not allocation_id or not route_targets:
            raise RuntimeError("VM-HA runtime binding requires complete provisioning intent")
        credential_set = self._vm_ha_credentials
        if credential_set is None or credential_set.project_id != self.project_id:
            raise RuntimeError("VM-HA runtime credential identity is unavailable")
        credentials_by_node: dict[str, VMHACredentialIdentity] = credential_set.by_node()
        if set(credentials_by_node) != {member.node_id for member in vm_ha.members}:
            raise RuntimeError("VM-HA runtime credential member identity is incomplete")
        allocation = self.get_ha_allocation(allocation_id)
        if self._resource_id(allocation) != allocation_id:
            raise RuntimeError("VM-HA shared allocation changed identity during final re-read")
        from .vm_ha_cloud import (
            AllocationOwner,
            allocation_observation,
            network_interface_alias_allocation_ids,
        )

        allocation_owner = allocation_observation(allocation_id, allocation).owner

        nodes: list[VMHARuntimeNodeBinding] = []
        alias_owners: list[AllocationOwner] = []
        for member in vm_ha.members:
            credential = credentials_by_node[member.node_id]
            instance_name = f"{spec.name}-{member.instance_index}"
            instance = self._get_ha_instance_by_name(client, instance_name)
            compute_id = self._resource_id(instance)
            if not compute_id:
                raise RuntimeError(f"VM-HA Compute identity unavailable for {instance_name}")
            interfaces = instance.interfaces
            if len(interfaces) != 1 or not interfaces[0].name:
                raise RuntimeError(f"VM-HA {instance_name} must have one authoritative NIC")
            interface_name = interfaces[0].name
            alias_allocation_ids = network_interface_alias_allocation_ids(
                interfaces[0],
                description=f"VM-HA {instance_name} NIC {interface_name}",
            )
            if allocation_id in alias_allocation_ids:
                alias_owners.append(AllocationOwner(compute_id, interface_name))
            status_interfaces = instance.interface_status
            if len(status_interfaces) != 1:
                raise RuntimeError(f"VM-HA {instance_name} has ambiguous runtime NIC state")
            address = status_interfaces[0].address
            endpoint_address = self._normalize_ip_value(address) if address else None
            if not endpoint_address:
                raise RuntimeError(f"VM-HA {instance_name} has no authoritative peer endpoint")
            nodes.append(
                VMHARuntimeNodeBinding(
                    node_id=member.node_id,
                    role=VMHARole(member.role.value),
                    compute_id=compute_id,
                    network_interface_name=interface_name,
                    peer_endpoint=f"{endpoint_address}:9443",
                    nebius_credentials_path=installed_vm_ha_credential_path(
                        node_id=member.node_id,
                        generation_id=vm_ha.generation.generation_id,
                        credential_sha256=credential.credential_sha256,
                    ),
                    nebius_credentials_sha256=credential.credential_sha256,
                )
            )

        if len(alias_owners) != 1:
            raise RuntimeError("VM-HA passive Compute NIC conflicts with shared alias ownership")
        if allocation_owner != alias_owners[0]:
            raise RuntimeError("VM-HA shared allocation owner does not match the exact member NIC")
        active = next(node for node in nodes if node.role is VMHARole.ACTIVE)
        configured_active_owner = AllocationOwner(
            active.compute_id,
            active.network_interface_name,
        )
        if rolling_owner is not None:
            if allocation_owner != AllocationOwner(
                rolling_owner.compute_id, rolling_owner.network_interface_name
            ):
                raise RuntimeError("VM-HA rolling owner changed during runtime binding")
        elif allocation_owner != configured_active_owner and (
            allocation_owner is None
            or not self._is_retained_vm_ha_owner(allocation_id, allocation_owner)
        ):
            raise RuntimeError("VM-HA shared allocation is not exact on configured active")
        final_allocation = self.get_ha_allocation(allocation_id)
        if self._resource_id(final_allocation) != allocation_id or (
            allocation_observation(allocation_id, final_allocation).owner != allocation_owner
        ):
            raise RuntimeError("VM-HA shared allocation ownership changed during final binding")

        digests = vm_ha.generation.digests
        return VMHARuntimeBinding(
            cluster_id=vm_ha.cluster_id,
            shared_allocation_id=allocation_id,
            nodes=t.cast(tuple[VMHARuntimeNodeBinding, VMHARuntimeNodeBinding], tuple(nodes)),
            route_targets=route_targets,
            enforced_sources=self._vm_ha_enforced_source_bindings(client, spec, route_targets),
            migration_routes=self._vm_ha_migration_route_bindings(
                spec, route_targets, allocation_id
            ),
            route_runtime_id=VMHARuntimeBinding.derive_route_runtime_id(
                vm_ha.cluster_id, allocation_id, route_targets
            ),
            generation_id=vm_ha.generation.generation_id,
            configuration_digest=digests.configuration,
            static_routes_digest=digests.static_routes,
            bgp_policy_digest=digests.bgp_policy,
            nebius_project_id=credential_set.project_id,
            nebius_service_account_id=credential_set.service_account_id,
            nebius_authorized_key_id=credential_set.authorized_key_id,
        )

    @staticmethod
    def _instance_boot_disk_id(instance: ObservedInstance) -> str:
        return instance.boot_disk_id

    @staticmethod
    def _metadata_revision(resource: Observed | None) -> str:
        return "" if resource is None else str(resource.resource_version or "")

    @staticmethod
    def _public_allocation_id(interface: NetworkInterface) -> str:
        return interface.public.allocation_id if interface.public is not None else ""

    @staticmethod
    def _shared_allocation_approval(
        allocation_id: str, allocation: ObservedAllocation
    ) -> dict[str, object]:
        """The secret-free approval fields of the observed shared allocation."""
        owner = allocation_observation(allocation_id, allocation).owner
        return {
            "allocation_id": allocation_id,
            "parent_id": allocation.parent_id,
            "private_subnet_id": allocation.requested_subnet_id if allocation.private else "",
            "public_shape_present": allocation.public,
            "resource_revision": VMManager._metadata_revision(allocation),
            "owner": (
                None
                if owner is None
                else {
                    "compute_id": owner.instance_id,
                    "network_interface_name": owner.network_interface_name,
                }
            ),
        }

    @staticmethod
    def _approval_member(name: str, instance: ObservedInstance, public_ip: str) -> dict:
        """The secret-free approval fields of one observed HA member."""
        from .vm_ha_cloud import network_interface_alias_allocation_ids

        if len(instance.interfaces) != 1:
            raise RuntimeError(f"VM-HA approval found ambiguous NICs on {name}")
        interface = instance.interfaces[0]
        nic_name = interface.name
        if not nic_name:
            raise RuntimeError(f"VM-HA approval found an unnamed NIC on {name}")
        return {
            "aliases": list(
                network_interface_alias_allocation_ids(
                    interface,
                    description=f"VM-HA approval {name} NIC {nic_name}",
                )
            ),
            "boot_disk_id": instance.boot_disk_id,
            "compute_id": VMManager._resource_id(instance),
            "compute_revision": VMManager._metadata_revision(instance),
            "instance_name": name,
            "network_interface_name": nic_name,
            "parent_id": instance.parent_id,
            "primary_allocation_id": interface.primary_allocation_id,
            "public_allocation_id": VMManager._public_allocation_id(interface),
            "public_ip": public_ip,
            "subnet_id": interface.subnet_id,
            "state": instance_cloud_state(instance).value,
            "present": True,
        }

    def observe_vm_ha_migration_state(
        self,
        spec: GatewayGroupSpec,
        local_prefixes: list[str] | None,
        *,
        retained_route_tables: t.Collection[str] = (),
    ) -> dict[str, object]:
        """Return a canonical, secret-free approval observation of cloud truth."""

        if spec.vm_ha is None or not self.project_id:
            raise RuntimeError("VM-HA approval observation requires exact HA intent")
        client = self._get_client()
        if client is None:
            raise RuntimeError("VM-HA approval observation requires the Nebius SDK")
        existing = self._discover_vm_ha_members(client, spec)

        members: list[dict[str, object]] = []
        for member in sorted(spec.vm_ha.members, key=lambda item: item.instance_index):
            name = f"{spec.name}-{member.instance_index}"
            observed = existing.get(name)
            if observed is None:
                members.append({"instance_name": name, "present": False})
                continue
            instance, public_ip = observed
            members.append(self._approval_member(name, instance, public_ip))

        allocation_name = f"{spec.name}-{spec.vm_ha.cluster_id}-shared-private-ip"
        allocation = self._find_ha_allocation_by_name(self._optional_cloud(client), allocation_name)
        shared: dict[str, object] = {
            "allocation_name": allocation_name,
            "present": allocation is not None,
        }
        if allocation is not None:
            allocation_id = self._resource_id(allocation)
            if not allocation_id:
                raise RuntimeError("VM-HA approval allocation has no identity")
            shared.update(self._shared_allocation_approval(allocation_id, allocation))

        from .ha_enforced_inventory import observe as observe_enforced_tables

        enforced_tables = observe_enforced_tables(
            self, client, spec, local_prefixes, allocation=str(shared.get("allocation_id") or "")
        )
        route_targets = (
            enforced_tables["targets"]
            if enforced_tables and enforced_tables["plan"] is not None
            else self._resolve_vm_ha_route_targets(client, spec, local_prefixes)
        )
        from .route_manager import NebiusSDKRouteBackend, RouteManager

        backend = NebiusSDKRouteBackend(client)
        from ..apply_approval import digest as route_snapshot_digest
        from .ordinary_route_ownership import snapshot as route_snapshot

        def route_row(route: ObservedRoute, route_table_id: str) -> dict[str, object]:
            prefix = RouteManager._route_destination_network(route)
            labels = backend._route_labels(route)
            return {
                "allocation_id": str(RouteManager._route_next_hop_allocation_id(route) or ""),
                "authority_labels": {
                    key: labels[key]
                    for key in sorted(backend._AUTHORITY_LABEL_KEYS)
                    if key in labels
                },
                "name": RouteManager._metadata_name(route),
                "prefix": "" if prefix is None else str(prefix),
                "route_id": RouteManager._metadata_id(route),
                "route_table_id": route_table_id,
                "revision": self._metadata_revision(route),
                "snapshot_sha256": route_snapshot_digest(route_snapshot(route)),
            }

        route_rows: list[dict[str, object]] = []
        for target in route_targets:
            if (
                not enforced_tables
                or enforced_tables["plan"] is None
                or target.workload_subnet_id not in enforced_tables["plan"]["sources"]
            ):
                backend.verify_target(target)
            route_rows.extend(
                route_row(route, target.route_table_id)
                for route in backend._raw_routes(target.route_table_id)
            )
        route_rows.extend(
            _vm_ha_retained_route_rows(
                backend,
                route_row,
                retained_route_tables=retained_route_tables,
                observed_tables={target.route_table_id for target in route_targets},
            )
        )
        route_rows.sort(
            key=lambda item: (
                str(item["route_table_id"]),
                str(item["prefix"]),
                str(item["route_id"]),
            )
        )
        return {
            "members": members,
            "project_id": self.project_id,
            "routes": route_rows,
            "route_targets": [target.model_dump(mode="json") for target in route_targets],
            "shared_allocation": shared,
            **(
                {
                    "enforced_table_plan": json.dumps(
                        enforced_tables["audit"], sort_keys=True, separators=(",", ":")
                    )
                }
                if enforced_tables and enforced_tables["audit"] is not None
                else {}
            ),
        }

    def build_vm_ha_lifecycle_members(
        self,
        spec: GatewayGroupSpec,
        public_targets: t.Mapping[str, str],
    ) -> tuple[VMHALifecycleMember, VMHALifecycleMember]:
        """Authoritatively reread every persisted member identity after provisioning."""

        if spec.vm_ha is None:
            raise RuntimeError("VM-HA lifecycle binding requires explicit HA")
        client = self._get_client()
        if client is None:
            raise RuntimeError("VM-HA lifecycle binding requires the Nebius SDK")
        from .vm_ha_cloud import network_interface_alias_allocation_ids

        members: list[VMHALifecycleMember] = []
        for member in sorted(spec.vm_ha.members, key=lambda item: item.instance_index):
            name = f"{spec.name}-{member.instance_index}"
            instance = self._get_ha_instance_by_name(client, name)
            interfaces = instance.interfaces
            if len(interfaces) != 1:
                raise RuntimeError(f"VM-HA lifecycle found ambiguous NICs on {name}")
            interface = interfaces[0]
            members.append(
                VMHALifecycleMember(
                    instance_index=member.instance_index,
                    instance_name=name,
                    node_id=member.node_id,
                    role=member.role.value,
                    compute_id=self._resource_id(instance) or "",
                    network_interface_name=interface.name,
                    public_ip=str(public_targets.get(name, "") or ""),
                    compute_revision=self._metadata_revision(instance),
                    disk_id=self._instance_boot_disk_id(instance),
                    network_interface_subnet_id=interface.subnet_id,
                    primary_allocation_id=interface.primary_allocation_id,
                    public_allocation_id=self._public_allocation_id(interface),
                    alias_allocation_ids=network_interface_alias_allocation_ids(
                        interface,
                        description=f"VM-HA lifecycle {name}",
                    ),
                )
            )
        return t.cast(tuple[VMHALifecycleMember, VMHALifecycleMember], tuple(members))

    def finalize_vm_ha_provisioning(
        self,
        spec: GatewayGroupSpec,
        local_prefixes: list[str] | None,
        public_targets: t.Mapping[str, str],
    ) -> tuple[VMHALifecycleMember, VMHALifecycleMember]:
        """Freeze one stable, transaction-bound aggregate before activation staging."""

        self._vm_ha_effect_spec = spec
        self._vm_ha_effect_prefixes = local_prefixes
        before = self._stable_vm_ha_effect_observation()
        self._verify_vm_ha_transaction_preconditions(spec, local_prefixes)
        members = self.build_vm_ha_lifecycle_members(spec, public_targets)
        after = self._stable_vm_ha_effect_observation()
        if before != after:
            raise RuntimeError("VM-HA cloud state changed during final provisioning proof")
        journal = self._vm_ha_journal
        if (
            journal is None
            or journal.state.transaction is None
            or normalize_vm_ha_observation(after) != journal.state.transaction.observation
        ):
            raise RuntimeError("VM-HA final provisioning proof does not match the transaction")
        return members

    def _vm_ha_enforced_source_bindings(
        self,
        client: CloudServices,
        spec: GatewayGroupSpec,
        route_targets: t.Iterable[VMHARouteTarget],
    ) -> dict[str, tuple[str, ...]]:
        """Bind enforced sources to subnets: the gateway project's, and the
        targeted (selected) workload subnets of other projects (REQ-048)."""
        from ..enforced_routing import Policy, prefixes, resolve_sources
        from .route_manager import RouteManager

        if spec.vm_ha is None:
            return {}
        manifests = spec.vm_ha.generation.logical_manifests
        policies = tuple(
            Policy(
                record["connection"],
                prefixes(record["enforced_routing"]["source_subnets"]),
                prefixes(record["enforced_routing"]["destinations"]),
                0,
            )
            for record in [
                *json.loads(manifests.static_routes_json),
                *json.loads(manifests.bgp_policy_json),
            ]
            if record.get("enforced_routing")
        )
        if not policies:
            return {}
        _, network_id, _ = self._resolve_gateway_network(client, spec)
        scope = Scope(self.project_id or "")
        try:
            raw_subnets = client.vpc.list_subnets_on(
                network_id=network_id,
                policy=ReadPolicy(request_kwargs=vm_ha_request_kwargs),
                list_context="Enforced route sources",
            )
        except NebiusIdentityError:
            # A subnet listed on another network.
            raw_subnets = None
        subnets = raw_subnets or ()
        gateway_name = str(self._gateway_subnet_settings(spec)["name"])
        gateway_ids = [s.id for s in subnets if scope.owns(s) and s.name == gateway_name]
        if raw_subnets is None or len(gateway_ids) != 1:
            raise RuntimeError(
                "Enforced routing subnet inventory lacks exact project and gateway identity"
            )
        targeted = {target.workload_subnet_id for target in route_targets}
        client.vpc.verify_workload_tenants(
            self.project_id or "",
            (s for s in subnets if s.id in targeted),
            policy=ReadPolicy(request_kwargs=vm_ha_request_kwargs),
        )
        manager = RouteManager(project_id=self.project_id)
        candidates: dict[str, tuple[str, ...]] = {}
        for s in subnets:
            if (scope.owns(s) or s.id in targeted) and not s.private_pools.use_network_pools:
                cidrs = []
                for p in manager._effective_subnet_cidrs(s):
                    cidrs.append(str(p))
                candidates[s.id] = tuple(cidrs)
        return resolve_sources(policies, candidates, gateway_subnet_id=gateway_ids[0])

    def _resolve_vm_ha_route_targets(
        self,
        client: CloudServices,
        spec: GatewayGroupSpec,
        local_prefixes: list[str] | None,
    ) -> tuple[VMHARouteTarget, ...]:
        if not self.project_id:
            raise RuntimeError("VM-HA route targets require an exact project ID")
        if not local_prefixes:
            raise RuntimeError("VM-HA route targets require gateway.local_prefixes")
        _, network_id, _ = self._resolve_gateway_network(client, spec)
        from .route_manager import RouteManager

        route_manager = RouteManager(project_id=self.project_id)
        policy = ReadPolicy(request_kwargs=vm_ha_request_kwargs)

        def observe() -> tuple[VMHARouteTarget, ...]:
            # Every subnet on the VPC, from any project (REQ-048): selection
            # stamps the gateway project on each target as the owner of its
            # route table, and verify_target proves the subnet from that
            # table's subnet list without reading the subnet.
            try:
                subnets = client.vpc.list_subnets_on(
                    network_id=network_id,
                    policy=policy,
                    list_context="VM HA route subnet",
                )
            except NebiusIdentityError as error:
                # A listed subnet on another network: the listing cannot be
                # trusted, the same failure as any incomplete page.
                raise NebiusPaginationError(
                    "VM HA route subnet inventory is unavailable"
                ) from error
            scope = Scope(self.project_id or "", spec.additional_workload_project_ids)
            targets = route_manager.resolve_vm_ha_route_targets(
                tuple(s for s in subnets if scope.selects_subnet(s)),
                local_prefixes,
                project_id=self.project_id or "",
                target_network_id=network_id,
                gateway_subnet_name=str(self._gateway_subnet_settings(spec)["name"]),
            )

            selected = {target.workload_subnet_id for target in targets}
            client.vpc.verify_workload_tenants(
                self.project_id or "",
                (s for s in subnets if s.id in selected),
                policy=policy,
            )
            return targets

        first = observe()
        if observe() != first:
            raise RuntimeError("VM-HA route target membership changed during binding")
        return first

    def _prepare_initial_enforced_tables(
        self, client: CloudServices
    ) -> tuple[VMHARouteTarget, ...] | None:
        """Prepare unattached receipt-bound targets for the first staged generation.

        Runtime writers cannot use them until the normal activation barrier has
        published and verified every subnet attachment.
        """
        journal = self._vm_ha_journal
        if journal is None or journal.state.transaction is None or journal.state.route_runtime_id:
            return None
        from .ha_enforced_rebind import PLAN_KEY
        from .ha_enforced_tables import TableJournal, Transition

        raw = dict(journal.state.transaction.resource_bindings).get(PLAN_KEY)
        if raw is None:
            return None
        plan = json.loads(raw)
        spec = self._vm_ha_effect_spec
        if spec is None:
            raise RuntimeError("HA enforced table preparation lacks its exact deployment spec")
        transition = Transition(
            client,
            TableJournal(self.project_id or "", plan["gateway"]),
            plan,
            allocation=self._vm_ha_shared_allocation_id or "",
            ordinary_bindings=dict(journal.state.transaction.resource_bindings),
        )
        return transition.prepare(
            admit=lambda: self._verify_vm_ha_transaction_preconditions(
                spec,
                self._vm_ha_effect_prefixes,
            )
        )

    def _attach_vm_ha_shared_allocation_initially(
        self,
        *,
        allocation_id: str,
        active_compute_id: str,
        active_network_interface_name: str,
    ) -> None:
        """Attach only from detached state; provisioning never performs a takeover."""
        from .vm_ha_cloud import allocation_observation

        expected = AllocationOwner(active_compute_id, active_network_interface_name)
        effect = "attach-shared-allocation-active"
        operation_id = self._begin_vm_ha_effect(effect, target_id=active_compute_id)
        observed = allocation_observation(
            allocation_id,
            self.get_ha_allocation(allocation_id),
        ).owner
        if observed == expected:
            self._complete_vm_ha_effect(
                effect,
                resource_updates={
                    "shared-allocation-owner-compute": active_compute_id,
                    "shared-allocation-owner-nic": active_network_interface_name,
                },
            )
            return
        if observed is not None:
            if not self._vm_ha_effect_has_accepted_operation(
                effect
            ) and self._is_retained_vm_ha_owner(allocation_id, observed):
                self._complete_vm_ha_effect(
                    effect,
                    resource_updates={
                        "shared-allocation-owner-compute": observed.instance_id,
                        "shared-allocation-owner-nic": observed.network_interface_name,
                    },
                )
                return
            raise RuntimeError(
                "VM-HA shared allocation is already attached outside configured active"
            )
        if self._vm_ha_effect_has_accepted_operation(effect):
            raise RuntimeError("VM-HA accepted attachment is not visible on the active member")
        self.set_ha_private_alias(
            active_compute_id,
            active_network_interface_name,
            allocation_id,
            True,
            operation_id,
        )
        confirmed = allocation_observation(
            allocation_id,
            self.get_ha_allocation(allocation_id),
        ).owner
        if confirmed != expected:
            raise RuntimeError("VM-HA shared allocation attachment postcondition was not observed")
        self._complete_vm_ha_effect(
            effect,
            resource_updates={
                "shared-allocation-owner-compute": active_compute_id,
                "shared-allocation-owner-nic": active_network_interface_name,
            },
        )

    def _is_retained_vm_ha_owner(
        self,
        allocation_id: str,
        owner: t.Any,
    ) -> bool:
        """Accept one exact transaction-bound owner during managed apply/resume."""

        journal = self._vm_ha_journal
        if (
            journal is None
            or journal.state.status
            not in {
                VMHALifecycleStatus.PROVISIONING,
                VMHALifecycleStatus.ACTIVATING,
            }
            or journal.state.allocation_id != allocation_id
            or journal.state.transaction is None
            or journal.state.transaction.predecessor_sha256 is None
        ):
            return False
        compute_id = str(getattr(owner, "instance_id", "") or "")
        nic_name = str(getattr(owner, "network_interface_name", "") or "")
        if not compute_id or not nic_name:
            return False
        bindings = vm_ha_effective_resource_bindings(
            dict(journal.state.transaction.resource_bindings)
        )
        if (
            bindings.get("shared-allocation-id") != allocation_id
            or bindings.get("shared-allocation-owner-compute") != compute_id
            or bindings.get("shared-allocation-owner-nic") != nic_name
        ):
            return False
        return any(
            member.compute_id == compute_id and member.network_interface_name == nic_name
            for member in journal.state.members
        )

    def check_changes(self, spec: GatewayGroupSpec) -> list[tuple[str, t.Any]]:
        """Check what changes would be applied without making them.

        Returns:
            List of (instance_name, VMDiff) tuples for all instances
        """
        print(f"[VMManager] Checking changes for {spec.instance_count} instance(s)...")

        client = self._get_client()
        if client is None:
            print("[VMManager] Cannot check changes: SDK not available")
            return []

        results: list[tuple[str, t.Any]] = []
        desired_spec = VMSpec.from_config(spec.vm_spec)

        for i in range(spec.instance_count):
            inst_name = f"{spec.name}-{i}"

            # Try to get existing VM and disk
            vm_obj = self._get_vm_by_name(client, inst_name)

            if vm_obj is None:
                # VM doesn't exist
                diff = self.diff_analyzer.compare(desired_spec, None)
                results.append((inst_name, diff))
                continue

            # The attachment identifies the running VM's disk even after a
            # rename or HA replacement. Missing disk evidence is not VM absence.
            boot_disk_id = self._instance_boot_disk_id(vm_obj)
            if not boot_disk_id:
                raise RuntimeError(f"Gateway VM {inst_name!r} has no exact boot disk attachment")
            disk_obj = self._get_disk_by_id(client, boot_disk_id)
            if disk_obj is None:
                from .recovery import DeploymentPrerequisite

                raise DeploymentPrerequisite("attached-boot-disk-unavailable")

            # Extract actual spec from live resources
            actual_image_id = disk_obj.source_image_id
            if not actual_image_id:
                raise RuntimeError("Attached disk source-image authority is unavailable")
            try:
                image = client.compute.get_image(
                    image_id=actual_image_id, policy=WORKSTATION_EXACT_READ
                )
            except NebiusIdentityError:
                raise RuntimeError("Attached disk source-image identity changed") from None
            actual_spec = VMSpec.from_live_vm(
                vm_obj,
                disk_obj,
                image_family=image.image_family,
            )

            # Compare
            diff = self.diff_analyzer.compare(desired_spec, actual_spec)
            results.append((inst_name, diff))

        return results

    def _get_vm_by_name(
        self, client: CloudServices, name: str, *, include_user_data: bool = False
    ) -> ObservedInstance | None:
        """Get one exact VM by name, treating only typed NOT_FOUND as absence."""
        if not self.project_id:
            raise RuntimeError("Gateway VM lookup requires an exact project ID")
        from .replacement_binding import admit, admit_absence

        try:
            vm = client.compute.get_instance_by_name(
                project_id=self.project_id,
                name=name,
                policy=WORKSTATION_EXACT_READ,
                include_user_data=include_user_data,
            )
        except NebiusIdentityError:
            raise RuntimeError(f"Gateway VM {name!r} returned an inexact identity") from None
        except Exception as error:
            raise RuntimeError(f"Gateway VM {name!r} could not be classified") from error
        if vm is None:
            admit_absence(client, self.project_id, name)
            return None
        admit(vm, name)
        return vm

    def _get_disk_by_id(self, client: CloudServices, disk_id: str) -> ObservedDisk | None:
        """Resolve the attached disk, treating only typed NOT_FOUND as absence."""
        if not self.project_id:
            raise RuntimeError("Boot disk lookup requires an exact project ID")
        if not disk_id:
            raise ValueError("Boot disk lookup requires an exact ID")
        try:
            disk = client.compute.get_disk(disk_id=disk_id, policy=VM_HA_EXACT_READ)
        except NebiusIdentityError:
            raise RuntimeError("Boot disk returned an inexact identity") from None
        except Exception as error:
            if failure_kind(error) is FailureKind.NOT_FOUND:
                return None
            raise RuntimeError("Boot disk identity could not be classified") from error
        if not Scope(self.project_id).owns(disk):
            raise RuntimeError("Boot disk returned an inexact identity")
        return disk

    @staticmethod
    def _gateway_subnet_settings(spec: GatewayGroupSpec) -> dict[str, t.Any]:
        subnet_cfg = spec.subnet or {}
        prefix_length_value = subnet_cfg.get("prefix_length")
        return {
            "name": str(subnet_cfg.get("name") or "vpngw-subnet").strip() or "vpngw-subnet",
            "cidr": str(subnet_cfg.get("cidr")).strip() if subnet_cfg.get("cidr") else None,
            "prefix_length": int(prefix_length_value) if prefix_length_value is not None else 24,
        }

    @staticmethod
    def _gateway_subnet_name(spec: GatewayGroupSpec) -> str:
        return str(VMManager._gateway_subnet_settings(spec)["name"])

    @staticmethod
    def _gateway_route_table_name(subnet_name: str) -> str:
        return f"{subnet_name}-routing-table"[:63]

    @staticmethod
    def _extract_explicit_subnet_networks(
        subnet_obj: ObservedSubnet,
    ) -> list[ipaddress.IPv4Network]:
        pools = subnet_obj.private_pools
        if pools.use_network_pools:
            return []

        networks: list[ipaddress.IPv4Network] = []
        for pool in pools.pools:
            for block in pool:
                if not block.cidr:
                    continue
                network = _parse_ipv4_network(block.cidr)
                if network is not None:
                    networks.append(network)
        return networks

    @staticmethod
    def _pool_networks(pool: ObservedPool) -> list[ipaddress.IPv4Network]:
        return [
            network
            for block in pool.cidrs
            if block.cidr and (network := _parse_ipv4_network(block.cidr)) is not None
        ]

    def _get_network_private_pools(
        self, client: CloudServices, network_obj: ObservedNetwork
    ) -> list[tuple[str, ObservedPool]]:
        """Each referenced private pool, kept with its read for a same-read extension."""
        return [
            (
                pool_id,
                client.vpc.get_pool(
                    pool_id=pool_id, policy=WORKSTATION_EXACT_READ, retain_source=True
                ),
            )
            for pool_id in self._network_private_pool_ids(network_obj)
            if pool_id
        ]

    @staticmethod
    def _network_private_pool_ids(network_obj: ObservedNetwork) -> tuple[str, ...]:
        """Each private pool reference, preferring a legacy ``pool_id`` when defined."""
        legacy = network_obj.legacy_private_pool_ids
        if legacy is None:
            return network_obj.private_pool_ids
        return tuple(
            older or current
            for older, current in zip(legacy, network_obj.private_pool_ids, strict=True)
        )

    def _ensure_network_pool_contains_cidr(
        self,
        client: CloudServices,
        network_obj: ObservedNetwork,
        desired_network: ipaddress.IPv4Network,
        *,
        strict: bool = False,
    ) -> None:

        from ..nebius.network_requests import extend_pool

        network_pools = self._get_network_private_pools(client, network_obj)
        for _, pool_obj in network_pools:
            for pool_network in self._pool_networks(pool_obj):
                if desired_network.subnet_of(pool_network):
                    return

        if len(network_pools) != 1:
            raise RuntimeError(
                f"Gateway subnet CIDR {desired_network} is outside the current network pool(s). "
                "Automatic pool extension is supported only when the target network has exactly "
                "one private pool. Extend the network pool manually or specify gateway_group.network_id "
                "for a network with a single private pool."
            )

        pool_id, pool_obj = network_pools[0]
        if strict:
            try:
                pool_obj = client.vpc.get_pool(
                    pool_id=pool_id, policy=WORKSTATION_EXACT_READ, retain_source=True
                )
            except Exception as error:
                raise RuntimeError(
                    "Network private pool could not be reread before extension"
                ) from error
        if strict:
            if pool_obj.id != pool_id:
                raise RuntimeError("Network private pool changed identity before extension")
            if pool_obj.parent_id != (self.project_id or ""):
                raise RuntimeError("Network private pool belongs to a different project")
            if pool_obj.resource_version < 1:
                raise RuntimeError("Network private pool has no authoritative resource version")

        current_cidrs = self._pool_networks(pool_obj)
        if strict and any(desired_network.subnet_of(network) for network in current_cidrs):
            return
        preserved_cidrs = {str(network) for network in current_cidrs}
        pool_name = pool_obj.name or pool_id
        print(
            f"[VMManager] Extending network private pool '{pool_name}' with {desired_network} ..."
        )

        update_operation = client.operations.submit(
            extend_pool(pool_obj, self.project_id or "", str(desired_network))
        )
        if not strict:
            return
        self._sync_preparation_operation(
            update_operation,
            action="Network private pool extension",
        )
        try:
            verified_pool = client.vpc.get_pool(pool_id=pool_id, policy=WORKSTATION_EXACT_READ)
        except Exception as error:
            raise RuntimeError("Extended network private pool could not be reread") from error
        if verified_pool.id != pool_id:
            raise RuntimeError("Extended network private pool changed identity")
        if verified_pool.parent_id != (self.project_id or ""):
            raise RuntimeError("Extended network private pool belongs to a different project")
        verified_cidrs = {str(network) for network in self._pool_networks(verified_pool)}
        required_cidrs = preserved_cidrs | {str(desired_network)}
        if not required_cidrs.issubset(verified_cidrs):
            raise RuntimeError(
                "Network private pool extension did not preserve every observed CIDR"
            )

    @staticmethod
    def _find_first_free_subnet_cidr(
        network_pool_cidrs: list[ipaddress.IPv4Network],
        existing_subnet_cidrs: list[ipaddress.IPv4Network],
        *,
        prefix_length: int,
    ) -> str | None:
        for pool_network in network_pool_cidrs:
            if prefix_length < pool_network.prefixlen:
                continue

            candidates: t.Iterable[ipaddress.IPv4Network]
            if prefix_length == pool_network.prefixlen:
                candidates = [pool_network]
            else:
                candidates = pool_network.subnets(new_prefix=prefix_length)

            for candidate in candidates:
                if any(candidate.overlaps(existing) for existing in existing_subnet_cidrs):
                    continue
                return str(candidate)

        return None

    def get_vm_public_ip(self, vm_name: str) -> str | None:
        """Get the public IP address of a VM by querying its network interfaces.

        Args:
            vm_name: Name of the VM instance

        Returns:
            Public IP address string, or None if not found
        """
        from .replacement_binding import ReplacementPending

        try:
            client = self._get_client()
            if client is None:
                return None

            vm_obj = self._get_vm_by_name(client, vm_name)
            if vm_obj is None:
                return None

            # The attached status address wins; the spec fallback is historical.
            return self._vm_public_ip_from_object(vm_obj)
        except ReplacementPending:
            raise
        except Exception:
            pass
        return None

    def get_allocation_ip(self, allocation_id: str) -> str | None:
        """Get the IP address from an allocation.

        Args:
            allocation_id: The allocation ID

        Returns:
            IP address string, or None if not found
        """
        try:
            client = self._get_client()
            if client is None:
                return None

            alloc = client.vpc.get_allocation(allocation_id=allocation_id)
            if alloc.id == allocation_id and alloc.public:
                return self._allocation_ip_from_obj(alloc)
        except Exception:
            pass
        return None

    def wait_for_vm_network(
        self,
        vm_name: str,
        ip_address: str,
        timeout: int = 180,
        *,
        username: str = "ubuntu",
        progress_callback: t.Callable[[], None] | None = None,
    ) -> bool:
        """Wait for authenticated SSH through the configured management policy.

        Args:
            vm_name: Name of the VM instance
            ip_address: Management IP address
            timeout: Maximum seconds to wait (default 180)
            username: Configured SSH management username

        Returns:
            True if VM became reachable, False if timeout
        """
        import subprocess
        import time

        print(f"[VMManager] Waiting for authenticated SSH to {vm_name} ({ip_address})...")
        start_time = time.monotonic()
        deadline = start_time + timeout
        if timeout <= 0:
            return False
        client_auth = self._require_ssh_client_auth()
        ssh_base = build_openssh_base_command(
            key_path=self._management_key_path if client_auth is None else None,
            client_auth=client_auth,
            connect_timeout=min(5, timeout),
            policy=self._ssh_policy,
            hostname=vm_name if self._ssh_policy is not None else None,
        )
        attempt = 0
        printed_progress = False

        while (remaining := deadline - time.monotonic()) > 0:
            attempt += 1
            try:
                result = subprocess.run(
                    [*ssh_base, f"{username}@{ip_address}", "true"],
                    capture_output=True,
                    text=True,
                    timeout=min(10, remaining),
                )
                if result.returncode == 0 and time.monotonic() <= deadline:
                    elapsed = int(time.monotonic() - start_time)
                    if printed_progress:
                        print()  # finish the progress line
                    print(f"[VMManager] ✓ {vm_name} is reachable (took {elapsed}s)")
                    return True
                detail = result.stderr.lower()
                if (
                    "host key verification failed" in detail
                    or "remote host identification has changed" in detail
                ):
                    raise RuntimeError(f"SSH host identity verification failed for {vm_name}")
            except subprocess.TimeoutExpired:
                pass

            if attempt % 3 == 0:
                print(".", end="", flush=True)
                printed_progress = True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(1, remaining))
            if progress_callback is not None:
                progress_callback()

        print(f"\n✗ Timeout waiting for {vm_name} to become reachable")
        return False

    def get_vm_allocations(self, vm_name: str) -> list[tuple[int, str]]:
        """Get allocation IDs attached to a VM's network interfaces.

        Args:
            vm_name: Name of the VM instance

        Returns:
            List of (nic_index, allocation_id) tuples
        """
        allocations: list[tuple[int, str]] = []
        try:
            client = self._get_client()
            if client is None:
                return allocations

            vm_obj = self._get_vm_by_name(client, vm_name)
            if vm_obj is None:
                return allocations

            # Extract allocation IDs from network interfaces
            for idx, nic in enumerate(vm_obj.interfaces):
                if nic.public is not None and nic.public.allocation_id:
                    allocations.append((idx, nic.public.allocation_id))
        except Exception:
            pass
        return allocations

    def check_vm_health(
        self,
        vm_name: str,
        public_ip: str,
        *,
        username: str = "ubuntu",
    ) -> dict:
        """Check if VM bootstrap completed and services are running.

        Args:
            vm_name: Name of the VM instance
            public_ip: Public IP address to connect to
            username: Configured SSH management username

        Returns:
            Dict with health status: {
                'reachable': bool,
                'cloud_init_complete': bool,
                'strongswan_installed': bool,
                'frr_installed': bool,
                'agent_installed': bool,
                'esp4_ready': bool,
                'esp4_reboot_pending': bool,
                'message': str
            }
        """
        import subprocess
        import time

        result: dict[str, t.Any] = {
            "reachable": False,
            "cloud_init_complete": False,
            "strongswan_installed": False,
            "frr_installed": False,
            "agent_installed": False,
            "esp4_ready": False,
            "esp4_reboot_pending": False,
            "message": "VM not reachable",
        }

        # Wait a moment for VM to boot and network to initialize
        time.sleep(2)
        client_auth = self._require_ssh_client_auth()
        ssh_base = build_openssh_base_command(
            key_path=self._management_key_path if client_auth is None else None,
            client_auth=client_auth,
            connect_timeout=5,
            policy=self._ssh_policy,
            hostname=vm_name if self._ssh_policy is not None else None,
        )
        ssh_target = f"{username}@{public_ip}"

        # Test SSH connectivity
        try:
            ssh_test = subprocess.run(
                ssh_base
                + [
                    ssh_target,
                    "echo connected",
                ],
                capture_output=True,
                timeout=10,
            )
        except Exception as e:
            result["message"] = f"SSH connection failed: {e}"
            return result
        if ssh_test.returncode != 0:
            detail = ssh_test.stderr.decode(errors="replace").lower()
            if (
                "host key verification failed" in detail
                or "remote host identification has changed" in detail
            ):
                raise RuntimeError(f"SSH host identity verification failed for {public_ip}")
            result["message"] = "SSH not ready yet"
            return result
        result["reachable"] = True

        # Check cloud-init status
        try:
            cloud_init_check = subprocess.run(
                ssh_base
                + [
                    ssh_target,
                    "cloud-init status --wait --long 2>/dev/null || cloud-init status",
                ],
                capture_output=True,
                timeout=30,
                text=True,
            )
            if (
                "done" in cloud_init_check.stdout.lower()
                or "status: done" in cloud_init_check.stdout.lower()
            ):
                result["cloud_init_complete"] = True
                # Also verify pip module is available (critical for package installation)
                pip_check = subprocess.run(
                    ssh_base
                    + [
                        ssh_target,
                        "python3 -m pip --version 2>/dev/null",
                    ],
                    capture_output=True,
                    timeout=10,
                    text=True,
                )
                if pip_check.returncode != 0:
                    # pip module not available yet, cloud-init might not be fully done
                    result["cloud_init_complete"] = False
        except Exception:
            pass

        if result["cloud_init_complete"]:
            try:
                esp4_check = subprocess.run(
                    ssh_base
                    + [
                        ssh_target,
                        (
                            "if [ -f /var/lib/nebius-vpngw/esp4-reboot-pending ]; then "
                            "echo reboot-pending; exit 75; "
                            "fi; "
                            "if [ -x /usr/local/bin/nebius-vpngw-esp4-preflight.sh ]; then "
                            "sudo /usr/local/bin/nebius-vpngw-esp4-preflight.sh --verify "
                            ">/dev/null 2>&1; "
                            "else "
                            "sudo modprobe esp4 >/dev/null 2>&1; "
                            "fi"
                        ),
                    ],
                    capture_output=True,
                    timeout=20,
                    text=True,
                )
                if esp4_check.returncode == 0:
                    result["esp4_ready"] = True
                elif esp4_check.returncode == 75 or "reboot-pending" in esp4_check.stdout:
                    result["esp4_reboot_pending"] = True
                    result["esp4_ready"] = False
            except Exception:
                result["esp4_ready"] = False

        # Check installed packages
        try:
            pkg_check = subprocess.run(
                ssh_base
                + [
                    ssh_target,
                    'dpkg -l charon-systemd frr 2>/dev/null | grep "^ii" && systemctl is-active nebius-vpngw-agent 2>/dev/null',
                ],
                capture_output=True,
                timeout=10,
                text=True,
            )
            if "charon-systemd" in pkg_check.stdout:
                result["strongswan_installed"] = True
            if "frr" in pkg_check.stdout:
                result["frr_installed"] = True
            if pkg_check.returncode == 0 and pkg_check.stdout.splitlines()[-1:] == ["active"]:
                result["agent_installed"] = True
        except Exception:
            pass

        # Generate status message
        if (
            result["cloud_init_complete"]
            and result["strongswan_installed"]
            and result["frr_installed"]
            and result["esp4_ready"]
        ):
            result["message"] = (
                "✓ VM ready: cloud-init complete, strongSwan and FRR installed, ESP4 ready"
            )
            if result["agent_installed"]:
                result["message"] += ", agent running"
        elif result["esp4_reboot_pending"]:
            result["message"] = "⏳ ESP4/kernel update prepared; waiting for gateway reboot"
        elif result["cloud_init_complete"] and not result["esp4_ready"]:
            result["message"] = "⚠ Cloud-init complete but ESP4 is not ready"
        elif result["cloud_init_complete"]:
            result["message"] = "⚠ Cloud-init complete but packages not verified"
        else:
            result["message"] = "⏳ Cloud-init still running (packages being installed)"

        return result

    def _get_client(self) -> NebiusClient | None:
        if self._closed:
            raise RuntimeError("VMManager is closed")
        if self._nebius_client is not None:
            return self._nebius_client
        try:
            self._nebius_client = NebiusClient.open(CliProfile(explicit_token=self.auth_token))
            return self._nebius_client
        except Exception as e:
            print(
                "[VMManager] Nebius SDK not available; install with 'pip install nebius'. "
                f"Running in dry scaffold mode: {e}"
            )
            return None

    @staticmethod
    def _optional_cloud(client: CloudServices | None) -> CloudServices | None:
        """Check availability without submitting an allocation request."""
        if client is None:
            return None
        return client if client.vpc.has_allocation_service() else None

    def _discover_existing_instances(
        self, client: CloudServices, spec: GatewayGroupSpec
    ) -> list[t.Any]:
        existing: list[t.Any] = []
        for i in range(spec.instance_count):
            inst_name = f"{spec.name}-{i}"
            vm_obj = self._get_vm_by_name(client, inst_name)
            if vm_obj:
                existing.append(vm_obj)
        return existing

    def _get_vm_by_name_for_ordinary_ssh_preflight(
        self,
        client: CloudServices,
        name: str,
    ) -> ObservedInstance | None:
        if not self.project_id:
            raise RuntimeError("Gateway SSH discovery requires an exact project ID")
        from .replacement_binding import admit, admit_absence

        try:
            # SSH identity discovery reads the private bootstrap: host-key
            # recovery and provenance come from the Compute-persisted cloud-init.
            response = client.compute.get_instance_by_name(
                project_id=self.project_id,
                name=name,
                policy=WORKSTATION_EXACT_READ,
                include_user_data=True,
            )
        except NebiusIdentityError as error:
            if error.response_missing:
                raise RuntimeError(f"Gateway SSH discovery returned no result for {name}") from None
            raise RuntimeError(f"Gateway VM {name} returned an inexact identity") from None
        except Exception as error:
            if failure_kind(
                error
            ) is FailureKind.AUTHENTICATION or error_chain_has_cli_authentication_failure(error):
                raise RuntimeError(
                    "Gateway cloud authentication failed during SSH trust discovery"
                ) from error
            raise RuntimeError(
                f"Gateway VM {name} could not be classified as existing or fresh"
            ) from error
        if response is None:
            admit_absence(client, self.project_id, name)
            return None
        admit(response, name)
        return response

    def inspect_ordinary_targets(self, names: t.Iterable[str]) -> dict[str, tuple[str, str]]:
        """Read exact Compute and transport identities; only typed absence is omitted."""
        client = self._get_client()
        if client is None:
            raise RuntimeError("Ordinary apply requires authoritative Compute discovery")
        targets = {}
        for name in names:
            instance = self._get_vm_by_name_for_ordinary_ssh_preflight(client, name)
            if instance is None:
                continue
            target = self._vm_public_ip_from_object(instance)
            if not target:
                raise RuntimeError("Existing gateway has no authoritative SSH target")
            targets[name] = (str(self._resource_id(instance)), target)
        return targets

    @staticmethod
    def _vm_public_ip_from_object(vm_obj: ObservedInstance) -> str | None:
        """The first NIC's attached public address, else its historical spec address."""
        if vm_obj.interface_status:
            address = vm_obj.interface_status[0].public_address
            if address:
                return address.split("/", 1)[0]
        if vm_obj.interfaces:
            public = vm_obj.interfaces[0].public
            legacy = public.legacy_address if public is not None else None
            if legacy:
                return legacy.split("/", 1)[0]
        return None

    def _get_vm_by_name_for_vm_ha_preflight(
        self, client: CloudServices, name: str
    ) -> ObservedInstance | None:
        if not self.project_id:
            raise RuntimeError("VM-HA member discovery requires an exact project ID")
        from .authority_observation import AuthorityUnavailable, read_compute
        from .replacement_binding import admit, admit_absence

        try:
            response = client.compute.get_instance_by_name(
                project_id=self.project_id,
                name=name,
                policy=ReadPolicy(runner=read_compute),
                allow_absence=False,
                include_user_data=True,
            )
        except NebiusIdentityError:
            raise RuntimeError(f"VM-HA member {name} returned an inexact identity") from None
        except Exception as error:
            cause = (
                error.__cause__
                if isinstance(error, AuthorityUnavailable) and error.__cause__ is not None
                else error
            )
            if failure_kind(cause) is FailureKind.NOT_FOUND:
                admit_absence(client, self.project_id, name)
                return None
            if failure_kind(
                cause
            ) is FailureKind.AUTHENTICATION or error_chain_has_cli_authentication_failure(error):
                raise RuntimeError(
                    "VM-HA cloud authentication failed while discovering gateway members"
                ) from cause
            raise RuntimeError(
                f"VM-HA member {name} could not be classified as existing or fresh"
            ) from cause
        if response is None:
            raise RuntimeError(f"VM-HA member {name} returned an inexact identity")
        admit(response, name)
        return response

    def _discover_vm_ha_members(
        self, client: CloudServices, spec: GatewayGroupSpec
    ) -> dict[str, tuple[t.Any, str]]:
        existing: dict[str, tuple[t.Any, str]] = {}
        for index in range(spec.instance_count):
            name = f"{spec.name}-{index}"
            vm_obj = self._get_vm_by_name_for_vm_ha_preflight(client, name)
            if vm_obj is None:
                continue
            public_ip = self._vm_public_ip_from_object(vm_obj)
            if not public_ip:
                raise RuntimeError(
                    f"Existing VM-HA member {name} has no readable public SSH address"
                )
            existing[name] = (vm_obj, public_ip)
        return existing

    def _require_vm_ha_member_snapshot(
        self,
        client: CloudServices,
        spec: GatewayGroupSpec,
        expected: dict[str, tuple[t.Any, str]],
    ) -> None:
        current = self._discover_vm_ha_members(client, spec)
        if set(current) != set(expected):
            raise RuntimeError("VM-HA member set changed after SSH identity verification")
        for name, (expected_vm, expected_ip) in expected.items():
            current_vm, current_ip = current[name]
            expected_id = self._resource_id(expected_vm)
            current_id = self._resource_id(current_vm)
            if not expected_id or current_id != expected_id or current_ip != expected_ip:
                raise RuntimeError(f"VM-HA member {name} changed identity after SSH verification")

    def discover_vm_ha_members(self, spec: GatewayGroupSpec) -> dict[str, str]:
        """Classify existing members with read-only Compute calls only."""

        if spec.vm_ha is None:
            return {}
        client = self._get_client()
        if client is None:
            raise RuntimeError("VM-HA member discovery requires the Nebius SDK")
        snapshot = self._discover_vm_ha_members(client, spec)
        self._vm_ha_ssh_preflight_snapshot = dict(snapshot)
        return {name: public_ip for name, (_, public_ip) in snapshot.items()}

    def discover_ordinary_gateway_members(self, spec: GatewayGroupSpec) -> dict[str, str]:
        """Classify existing ordinary gateway VMs with strict read-only Compute calls."""

        if spec.vm_ha is not None:
            raise RuntimeError("Ordinary SSH discovery cannot inspect a VM-HA plan")
        client = self._get_client()
        if client is None:
            raise RuntimeError("Gateway SSH discovery requires the Nebius SDK")
        snapshot: dict[str, tuple[ObservedInstance, str]] = {}
        for index in range(spec.instance_count):
            name = f"{spec.name}-{index}"
            vm_obj = self._get_vm_by_name_for_ordinary_ssh_preflight(client, name)
            if vm_obj is None:
                continue
            public_ip = self._vm_public_ip_from_object(vm_obj)
            if not public_ip:
                raise RuntimeError(f"Existing gateway VM {name} has no readable public SSH address")
            snapshot[name] = (vm_obj, public_ip)
        self._ordinary_ssh_preflight_snapshot = dict(snapshot)
        return {name: public_ip for name, (_, public_ip) in snapshot.items()}

    def _get_vm_by_id_for_ordinary_ssh_preflight(
        self,
        client: CloudServices,
        compute_id: str,
    ) -> ObservedInstance:
        try:
            return client.compute.get_instance(
                instance_id=compute_id, policy=WORKSTATION_EXACT_READ, include_user_data=True
            )
        except NebiusIdentityError:
            raise RuntimeError("Gateway Compute identity changed after SSH preflight") from None
        except Exception as error:
            raise RuntimeError("Gateway Compute identity changed after SSH preflight") from error

    def ordinary_ssh_trust_bindings(
        self,
        spec: GatewayGroupSpec,
        *,
        retained_hosts: t.Iterable[str],
    ) -> dict[str, t.Callable[[], None]]:
        """Bind ordinary retained hosts to immutable Compute identity evidence."""

        if spec.vm_ha is not None or not self.project_id:
            raise RuntimeError("Ordinary SSH trust requires exact deployment identity")
        snapshot = self._ordinary_ssh_preflight_snapshot
        if snapshot is None:
            raise RuntimeError("Ordinary SSH trust requires prior member discovery")
        requested = set(retained_hosts)
        if requested - set(snapshot):
            raise RuntimeError("Ordinary gateway member set changed after discovery")
        client = self._get_client()
        if client is None:
            raise RuntimeError("Ordinary SSH trust requires the Nebius SDK")
        assertions: dict[str, t.Callable[[], None]] = {}
        for name in sorted(requested):
            vm_obj, public_ip = snapshot[name]
            expected = self._vm_ha_ssh_member_signature(vm_obj)
            if (
                not expected[0]
                or expected[1] != name
                or expected[2] != self.project_id
                or expected[4] != public_ip
            ):
                raise RuntimeError(f"Gateway Compute binding is incomplete for {name}")

            def assert_current(
                *,
                expected_signature: tuple[str, str, str, str, str, str] = expected,
                expected_name: str = name,
            ) -> None:
                current = self._get_vm_by_id_for_ordinary_ssh_preflight(
                    client,
                    expected_signature[0],
                )
                if self._vm_ha_ssh_member_signature(current) != expected_signature:
                    raise RuntimeError(f"Gateway SSH trust evidence changed for {expected_name}")

            assertions[name] = assert_current
        self._ordinary_ssh_binding_assertions = dict(assertions)
        return assertions

    def recover_ordinary_ssh_host_keys(
        self,
        hostnames: frozenset[str],
        *,
        spec: GatewayGroupSpec,
    ) -> dict[str, SSHHostKeyRecovery]:
        """Recover exact ordinary product identities from authenticated cloud-init."""

        if spec.vm_ha is not None or not self.project_id:
            raise RuntimeError("Ordinary SSH recovery requires exact deployment identity")
        snapshot = self._ordinary_ssh_preflight_snapshot
        if snapshot is None:
            raise RuntimeError("Ordinary SSH recovery requires prior member discovery")
        expected_names = {f"{spec.name}-{index}" for index in range(spec.instance_count)}
        if set(hostnames) - expected_names:
            raise RuntimeError("Ordinary SSH recovery member is outside the deployment plan")
        recovered: dict[str, SSHHostKeyRecovery] = {}
        for name in sorted(hostnames):
            observed = snapshot.get(name)
            assertion = self._ordinary_ssh_binding_assertions.get(name)
            if observed is None or assertion is None:
                continue
            assertion()
            vm_obj, _public_ip = observed
            cloud_init = cloud_init_text(vm_obj)
            if (
                f"path: {VM_HA_SSH_HOST_KEY_PATH}" not in cloud_init
                and f"HostKey {VM_HA_SSH_HOST_KEY_PATH}" not in cloud_init
            ):
                continue
            recovered[name] = SSHHostKeyRecovery(
                hostname=name,
                private_key=recover_product_host_key(
                    vm_obj,
                    path=VM_HA_SSH_HOST_KEY_PATH,
                ),
                assert_current=assertion,
            )
        return recovered

    def enroll_ordinary_ssh_host_keys(
        self,
        spec: GatewayGroupSpec,
        hostnames: frozenset[str],
        *,
        management_public_key: str | None,
        username: str,
    ) -> dict[str, SSHHostKeyEnrollment]:
        """Enroll exactly one unchanged pre-branch ordinary gateway member."""

        if spec.vm_ha is not None or not self.project_id:
            raise RuntimeError("Ordinary SSH enrollment requires exact deployment identity")
        if len(hostnames) != 1:
            raise RuntimeError("Ordinary SSH enrollment requires exactly one retained member")
        snapshot = self._ordinary_ssh_preflight_snapshot
        if snapshot is None:
            raise RuntimeError("Ordinary SSH enrollment requires prior member discovery")
        name = next(iter(hostnames))
        observed = snapshot.get(name)
        assertion = self._ordinary_ssh_binding_assertions.get(name)
        if observed is None or assertion is None:
            raise RuntimeError("Ordinary SSH enrollment member changed after discovery")
        vm_obj, public_ip = observed
        signature = self._vm_ha_ssh_member_signature(vm_obj)
        compute_id, instance_name, parent_id = signature[:3]
        if (
            not compute_id
            or instance_name != name
            or parent_id != self.project_id
            or signature[4] != public_ip
        ):
            raise RuntimeError("Ordinary SSH enrollment Compute binding is incomplete")
        binding_digest = self._ordinary_compute_binding_digest(signature, spec.region)
        self._management_public_key = management_public_key
        client_auth = self._require_ssh_client_auth()
        if client_auth is None:
            raise ValueError("Ordinary SSH enrollment requires the configured public client key")
        enrollment = enroll_ordinary_ssh_host_key(
            OrdinarySSHEnrollmentTarget(
                hostname=name,
                transport_address=public_ip,
                compute_id=compute_id,
                project_id=parent_id,
                instance_name=instance_name,
                region_id=str(spec.region or ""),
                compute_binding_sha256=binding_digest,
                assert_current=assertion,
            ),
            client_auth=client_auth,
            username=username,
        )
        return {name: enrollment}

    @staticmethod
    def _ordinary_compute_binding_digest(
        signature: tuple[str, str, str, str, str, str],
        region: str | None,
    ) -> str:
        return hashlib.sha256(
            json.dumps(
                {
                    "compute_signature": signature,
                    "region_id": str(region or ""),
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()

    def ordinary_migration_ssh_imports(
        self,
        spec: GatewayGroupSpec,
        *,
        ordinary_scope: VMHASSHTrustScope,
        hostnames: t.Iterable[str],
    ) -> dict[str, TrustedSSHMemberImport]:
        """Rebind ordinary receipt members to unchanged migration Compute resources."""

        if spec.vm_ha is None or not self.project_id:
            raise RuntimeError("Ordinary SSH trust import requires a VM-HA migration plan")
        snapshot = self._vm_ha_ssh_preflight_snapshot
        if snapshot is None:
            raise RuntimeError("Ordinary SSH trust import requires prior member discovery")
        imports: dict[str, TrustedSSHMemberImport] = {}
        for name in sorted(set(hostnames)):
            observed = snapshot.get(name)
            assertion = self._vm_ha_ssh_binding_assertions.get(name)
            member = managed_ssh_trust_member(ordinary_scope, name)
            if observed is None or assertion is None:
                raise RuntimeError("Ordinary SSH trust import member changed after discovery")
            if member is None:
                raise RuntimeError(
                    "Ordinary gateway managed SSH receipt is unavailable; run ordinary apply "
                    "with the original configuration before vm-ha"
                )
            vm_obj, public_ip = observed
            signature = self._vm_ha_ssh_member_signature(vm_obj)
            if (
                not signature[0]
                or signature[1] != name
                or signature[2] != self.project_id
                or signature[4] != public_ip
            ):
                raise RuntimeError("Ordinary SSH trust import Compute binding is incomplete")
            binding_digest = self._ordinary_compute_binding_digest(signature, spec.region)
            prior_binding = member.authority.compute_binding_sha256
            if prior_binding is not None and not hmac.compare_digest(
                prior_binding,
                binding_digest,
            ):
                raise RuntimeError("Ordinary SSH trust receipt Compute binding changed")
            imports[name] = TrustedSSHMemberImport(
                hostname=name,
                pins=member.pins,
                predecessor_receipt_sha256=member.receipt_sha256,
                compute_binding_sha256=binding_digest,
                assert_current=assertion,
            )
        return imports

    def prepare_ordinary_ssh_policy(
        self,
        spec: GatewayGroupSpec,
        planned_instances: t.Iterable[t.Any],
        *,
        trust_scope: VMHASSHTrustScope,
        recreate: bool,
        management_public_key: str | None,
        dry_run: bool,
        username: str,
        legacy_host_key_enrollments: t.Mapping[str, SSHHostKeyEnrollment] | None = None,
    ) -> SSHTrustPolicy:
        """Pre-pin ordinary gateway SSH identities before any cloud mutation."""

        instances = tuple(planned_instances)
        self._management_public_key = management_public_key
        existing = self.discover_ordinary_gateway_members(spec)
        missing = {instance.hostname for instance in instances} - set(existing)
        if missing:
            require_bootstrap_public_key(management_public_key)
        enrollment = {
            instance.hostname
            for instance in instances
            if recreate or instance.hostname not in existing
        }
        # Recreate changes the Compute object, never the stable SSH identity.
        # Present members are both enrollment targets and retained identities;
        # they must supply the original private key locally or through exact
        # authenticated product cloud-init recovery.
        retained = set(existing)
        targets: list[tuple[str, str]] = []
        aliases: dict[str, tuple[str, ...]] = {}
        for instance in instances:
            configured = str(getattr(instance, "external_ip", "") or "").strip()
            discovered = str(existing.get(instance.hostname) or "").strip()
            target = discovered or configured or instance.hostname
            targets.append((instance.hostname, target))
            aliases[instance.hostname] = tuple(
                alias
                for alias in (configured, discovered)
                if alias and alias not in {instance.hostname, target}
            )
        bindings = self.ordinary_ssh_trust_bindings(spec, retained_hosts=retained)
        policy = require_vm_ha_ssh_policy(
            tuple(targets),
            enrollment_hosts=enrollment,
            management_key_path=self._management_key_path,
            management_public_key=management_public_key,
            require_management_key=False,
            trust_scope=trust_scope,
            allow_managed_repair=True,
            persist_default_host_keys=not dry_run,
            additional_aliases=aliases,
            retained_hosts=retained,
            allow_default_known_hosts_import=not dry_run,
            default_known_hosts_bindings=bindings,
            host_identity_recovery=lambda hostnames: self.recover_ordinary_ssh_host_keys(
                hostnames,
                spec=spec,
            ),
            allow_legacy_ordinary_enrollment=(not recreate and len(retained) == 1),
            legacy_host_key_enrollments=legacy_host_key_enrollments,
        )
        self.verify_ordinary_existing_identities(
            {name: existing[name] for name in sorted(retained)},
            policy=policy,
            username=username,
        )
        return policy

    def _get_vm_by_id_for_vm_ha_preflight(
        self, client: CloudServices, compute_id: str
    ) -> ObservedInstance:
        from .authority_observation import AuthorityUnavailable, read_compute

        try:
            value = client.compute.get_instance(
                instance_id=compute_id,
                policy=ReadPolicy(runner=read_compute),
                include_user_data=True,
            )
        except NebiusIdentityError:
            raise AuthorityUnavailable("compute-response-incomplete") from None
        if not all((value.id, value.name, value.parent_id)):
            raise AuthorityUnavailable("compute-response-incomplete")
        return value

    def _vm_ha_ssh_member_signature(
        self, vm_obj: ObservedInstance
    ) -> tuple[str, str, str, str, str, str]:
        return (
            self._resource_id(vm_obj) or "",
            vm_obj.name,
            vm_obj.parent_id,
            str(vm_obj.resource_version or ""),
            self._vm_public_ip_from_object(vm_obj) or "",
            vm_obj.user_data_sha256,
        )

    def _validate_vm_ha_ssh_member_binding(
        self,
        *,
        name: str,
        vm_obj: t.Any,
        public_ip: str,
        spec: GatewayGroupSpec,
        lifecycle_snapshot: VMHALifecycleSnapshot | None,
        require_lifecycle_identity: bool = False,
    ) -> FormerVMHAProvenance:
        if spec.vm_ha is None or not self.project_id:
            raise RuntimeError("VM-HA SSH recovery requires exact deployment identity")
        signature = self._vm_ha_ssh_member_signature(vm_obj)
        try:
            index = int(name.rsplit("-", 1)[1])
        except (IndexError, ValueError) as error:
            raise RuntimeError("VM-HA SSH recovery member identity is malformed") from error
        if (
            not signature[0]
            or signature[1] != name
            or signature[2] != self.project_id
            or signature[4] != public_ip
            or index not in {0, 1}
        ):
            raise RuntimeError("VM-HA SSH recovery Compute binding is incomplete")
        provenance = compute_provisioning_provenance(vm_obj)
        if provenance is FormerVMHAProvenance.CURRENT_MARKER:
            marker = parse_provisioning_marker(vm_obj)
            topology = (
                validate_provisioning_marker(
                    marker,
                    expected_instance_index=index,
                    gateway_name=spec.name,
                    allocation_name=(f"{spec.name}-{spec.vm_ha.cluster_id}-shared-private-ip"),
                    cluster_id=spec.vm_ha.cluster_id,
                )
                if marker is not None
                else None
            )
            if topology is None:
                raise RuntimeError("VM-HA SSH recovery provisioning identity does not match")
            if not require_lifecycle_identity:
                return provenance
        if provenance not in {
            None,
            FormerVMHAProvenance.LEGACY_RUNTIME,
            FormerVMHAProvenance.CURRENT_MARKER,
        }:
            raise RuntimeError("VM-HA SSH recovery has no product provisioning identity")
        if lifecycle_snapshot is None:
            raise RuntimeError("VM-HA legacy SSH recovery requires hardened lifecycle authority")
        lifecycle = lifecycle_snapshot.state
        planned = {f"{spec.name}-{member.instance_index}": member for member in spec.vm_ha.members}
        lifecycle_members = lifecycle_member_map(lifecycle)
        member = lifecycle_members.get(name)
        if (
            lifecycle.status
            not in {
                VMHALifecycleStatus.PROVISIONING,
                VMHALifecycleStatus.ACTIVATING,
                VMHALifecycleStatus.ACTIVE,
            }
            or lifecycle.project_id != self.project_id
            or lifecycle.gateway_name != spec.name
            or lifecycle.cluster_id != spec.vm_ha.cluster_id
            or set(lifecycle_members) != set(planned)
            or member is None
            or member.compute_id != signature[0]
            or member.public_ip != public_ip
            or member.node_id != planned[name].node_id
            or member.role != planned[name].role.value
            or (
                provenance is None
                and (
                    planned[name].role is not VMHARole.ACTIVE
                    or member.role != VMHARole.ACTIVE.value
                )
            )
        ):
            raise RuntimeError("VM-HA legacy SSH recovery lifecycle binding does not match")
        return FormerVMHAProvenance.LIFECYCLE_STATE if provenance is None else provenance

    def _validate_ordinary_to_vm_ha_ssh_member_binding(
        self,
        *,
        name: str,
        vm_obj: t.Any,
        public_ip: str,
        spec: GatewayGroupSpec,
        lifecycle_snapshot: VMHALifecycleSnapshot | None = None,
    ) -> None:
        """Bind the one retained ordinary active without requiring prior HA provenance."""

        if spec.vm_ha is None or not self.project_id:
            raise RuntimeError("VM-HA SSH migration requires exact deployment identity")
        active_names = {
            f"{spec.name}-{member.instance_index}"
            for member in spec.vm_ha.members
            if member.role is VMHARole.ACTIVE
        }
        signature = self._vm_ha_ssh_member_signature(vm_obj)
        if (
            active_names != {name}
            or not signature[0]
            or signature[1] != name
            or signature[2] != self.project_id
            or signature[4] != public_ip
        ):
            raise RuntimeError("Ordinary-to-HA SSH migration Compute binding is incomplete")
        if lifecycle_snapshot is None:
            return
        lifecycle = lifecycle_snapshot.state
        planned = {f"{spec.name}-{member.instance_index}": member for member in spec.vm_ha.members}
        lifecycle_members = lifecycle_member_map(lifecycle)
        lifecycle_member = lifecycle_members.get(name)
        planned_member = planned.get(name)
        if (
            lifecycle.status
            not in {
                VMHALifecycleStatus.PROVISIONING,
                VMHALifecycleStatus.ACTIVATING,
                VMHALifecycleStatus.ACTIVE,
            }
            or lifecycle.project_id != self.project_id
            or lifecycle.gateway_name != spec.name
            or lifecycle.cluster_id != spec.vm_ha.cluster_id
            or set(lifecycle_members) != set(planned)
            or lifecycle_member is None
            or planned_member is None
            or lifecycle_member.compute_id != signature[0]
            or lifecycle_member.public_ip != public_ip
            or lifecycle_member.node_id != planned_member.node_id
            or lifecycle_member.role != planned_member.role.value
        ):
            raise RuntimeError("Ordinary-to-HA SSH migration lifecycle binding does not match")

    def vm_ha_ssh_trust_bindings(
        self,
        spec: GatewayGroupSpec,
        *,
        retained_hosts: t.Iterable[str],
        lifecycle_snapshot_loader: t.Callable[[], VMHALifecycleSnapshot | None] | None = None,
        ordinary_migration_hosts: t.Iterable[str] = (),
        require_lifecycle_identity: bool = False,
    ) -> dict[str, t.Callable[[], None]]:
        """Bind retained members to immutable Compute and provisioning evidence."""

        snapshot = self._vm_ha_ssh_preflight_snapshot
        if snapshot is None:
            raise RuntimeError("VM-HA SSH recovery requires prior member discovery")
        requested = set(retained_hosts)
        if requested - set(snapshot):
            raise RuntimeError("VM-HA SSH recovery member set changed after discovery")
        ordinary_migration = set(ordinary_migration_hosts)
        if ordinary_migration - requested or len(ordinary_migration) > 1:
            raise RuntimeError("VM-HA SSH migration member set is invalid")
        lifecycle_snapshot = self._vm_ha_ssh_lifecycle_snapshot
        if lifecycle_snapshot_loader is not None:
            lifecycle_snapshot = lifecycle_snapshot_loader()
            self._vm_ha_ssh_lifecycle_snapshot = lifecycle_snapshot
        client = self._get_client()
        if client is None:
            raise RuntimeError("VM-HA SSH recovery requires the Nebius SDK")
        assertions: dict[str, t.Callable[[], None]] = {}
        for name in sorted(requested):
            vm_obj, public_ip = snapshot[name]
            expected_signature = self._vm_ha_ssh_member_signature(vm_obj)
            ordinary_migration_member = name in ordinary_migration
            if ordinary_migration_member:
                self._validate_ordinary_to_vm_ha_ssh_member_binding(
                    name=name,
                    vm_obj=vm_obj,
                    public_ip=public_ip,
                    spec=spec,
                    lifecycle_snapshot=lifecycle_snapshot,
                )

            def assert_current(
                *,
                expected: tuple[str, str, str, str, str, str] = expected_signature,
                expected_name: str = name,
                expected_vm: t.Any = vm_obj,
                expected_public_ip: str = public_ip,
                expected_ordinary_migration: bool = ordinary_migration_member,
            ) -> None:
                raw_expected_provenance = (
                    None
                    if expected_ordinary_migration
                    else compute_provisioning_provenance(expected_vm)
                )
                assertion_lifecycle_snapshot = self._vm_ha_ssh_lifecycle_snapshot
                if lifecycle_snapshot_loader is not None and (
                    require_lifecycle_identity
                    or expected_ordinary_migration
                    or raw_expected_provenance in {None, FormerVMHAProvenance.LEGACY_RUNTIME}
                ):
                    assertion_lifecycle_snapshot = lifecycle_snapshot_loader()
                    self._vm_ha_ssh_lifecycle_snapshot = assertion_lifecycle_snapshot
                if expected_ordinary_migration:
                    self._validate_ordinary_to_vm_ha_ssh_member_binding(
                        name=expected_name,
                        vm_obj=expected_vm,
                        public_ip=expected_public_ip,
                        spec=spec,
                        lifecycle_snapshot=assertion_lifecycle_snapshot,
                    )
                    expected_provenance = None
                else:
                    expected_provenance = self._validate_vm_ha_ssh_member_binding(
                        name=expected_name,
                        vm_obj=expected_vm,
                        public_ip=expected_public_ip,
                        spec=spec,
                        lifecycle_snapshot=assertion_lifecycle_snapshot,
                        require_lifecycle_identity=require_lifecycle_identity,
                    )
                current = self._get_vm_by_id_for_vm_ha_preflight(client, expected[0])
                if self._vm_ha_ssh_member_signature(current) != expected:
                    raise SSHBootstrapConflict("VM-HA SSH recovery evidence changed")
                if expected_ordinary_migration:
                    self._validate_ordinary_to_vm_ha_ssh_member_binding(
                        name=expected_name,
                        vm_obj=current,
                        public_ip=expected[4],
                        spec=spec,
                        lifecycle_snapshot=assertion_lifecycle_snapshot,
                    )
                    current_provenance = None
                else:
                    current_provenance = self._validate_vm_ha_ssh_member_binding(
                        name=expected_name,
                        vm_obj=current,
                        public_ip=expected[4],
                        spec=spec,
                        lifecycle_snapshot=assertion_lifecycle_snapshot,
                        require_lifecycle_identity=require_lifecycle_identity,
                    )
                if current_provenance is not expected_provenance:
                    raise SSHBootstrapConflict("VM-HA SSH recovery evidence changed")
                if assertion_lifecycle_snapshot is not None and (
                    require_lifecycle_identity
                    or expected_ordinary_migration
                    or expected_provenance
                    in {
                        FormerVMHAProvenance.LEGACY_RUNTIME,
                        FormerVMHAProvenance.LIFECYCLE_STATE,
                    }
                ):
                    assertion_lifecycle_snapshot.assert_current()

            assertions[name] = SSHTrustBinding(
                hashlib.sha256(
                    json.dumps(expected_signature, separators=(",", ":")).encode()
                ).hexdigest(),
                assert_current,
            )
        self._vm_ha_ssh_binding_assertions = dict(assertions)
        return assertions

    def recover_vm_ha_ssh_host_keys(
        self,
        hostnames: frozenset[str],
        *,
        spec: GatewayGroupSpec,
        ordinary_migration_hosts: t.Iterable[str] = (),
    ) -> dict[str, SSHHostKeyRecovery]:
        """Recover exact product-generated private identities from persisted cloud-init."""

        snapshot = self._vm_ha_ssh_preflight_snapshot or {}
        ordinary_migration = set(ordinary_migration_hosts)
        if ordinary_migration - set(snapshot) or len(ordinary_migration) > 1:
            raise RuntimeError("VM-HA SSH migration member set is invalid")
        recovered: dict[str, SSHHostKeyRecovery] = {}
        for name in sorted(hostnames):
            observed = snapshot.get(name)
            assertion = self._vm_ha_ssh_binding_assertions.get(name)
            if observed is None or assertion is None:
                continue
            assertion()
            vm_obj, public_ip = observed
            if name in ordinary_migration:
                self._validate_ordinary_to_vm_ha_ssh_member_binding(
                    name=name,
                    vm_obj=vm_obj,
                    public_ip=public_ip,
                    spec=spec,
                )
                path = VM_HA_SSH_HOST_KEY_PATH
            else:
                provenance = self._validate_vm_ha_ssh_member_binding(
                    name=name,
                    vm_obj=vm_obj,
                    public_ip=public_ip,
                    spec=spec,
                    lifecycle_snapshot=self._vm_ha_ssh_lifecycle_snapshot,
                )
                path = (
                    VM_HA_SSH_HOST_KEY_PATH
                    if provenance
                    in {FormerVMHAProvenance.CURRENT_MARKER, FormerVMHAProvenance.LIFECYCLE_STATE}
                    else LEGACY_VM_HA_SSH_HOST_KEY_PATH
                )
            recovered[name] = SSHHostKeyRecovery(
                hostname=name,
                private_key=recover_product_host_key(vm_obj, path=path),
                assert_current=assertion,
            )
        return recovered

    def _classify_former_vm_ha_evidence(
        self,
        client: CloudServices,
        spec: GatewayGroupSpec,
        legacy_identities: t.Mapping[str, LegacyVMHAIdentity | None] | None = None,
        lifecycle_state: VMHALifecycleState | None = None,
    ) -> tuple[dict[str, tuple[t.Any, str]], FormerVMHAEvidence] | None:
        return classify_former_vm_ha_evidence(
            project_id=self.project_id,
            client=client,
            gateway_name=spec.name,
            resource_id=self._resource_id,
            instance_reader=self._get_vm_by_name_for_vm_ha_preflight,
            public_ip_reader=self._vm_public_ip_from_object,
            legacy_identities=legacy_identities,
            lifecycle_state=lifecycle_state,
        )

    def discover_former_vm_ha_candidate_members(
        self,
        spec: GatewayGroupSpec,
        *,
        lifecycle_state: VMHALifecycleState | None = None,
        allow_unmarked_runtime_probe: bool = False,
    ) -> dict[str, str]:
        """Find exact two-member runtime-probe candidates without VPC reads."""

        self._former_vm_ha_candidate_provenance = None
        if spec.vm_ha is not None or not self.project_id:
            return {}
        client = self._get_client()
        if client is None:
            raise RuntimeError("Former VM-HA discovery requires the Nebius SDK")
        members = self._discover_vm_ha_members(client, replace(spec, instance_count=2))
        if lifecycle_state is not None:
            expected = lifecycle_member_map(lifecycle_state)
            if set(members) != set(expected):
                raise RuntimeError("Former VM-HA lifecycle member set changed")
            for name, (instance, public_ip) in members.items():
                member = expected[name]
                interfaces = instance.interfaces
                if (
                    self._resource_id(instance) != member.compute_id
                    or len(interfaces) != 1
                    or interfaces[0].name != member.network_interface_name
                    or public_ip != member.public_ip
                ):
                    raise RuntimeError("Former VM-HA lifecycle member identity changed")
            self._former_vm_ha_candidate_provenance = FormerVMHAProvenance.LIFECYCLE_STATE
            self._former_vm_ha_lifecycle = lifecycle_state
            return {name: public_ip for name, (_, public_ip) in members.items()}
        provenances = {
            compute_provisioning_provenance(instance) for instance, _ in members.values()
        }
        provenances.discard(None)
        if not provenances:
            if allow_unmarked_runtime_probe and len(members) == 2:
                return {name: public_ip for name, (_, public_ip) in members.items()}
            return {}
        if (
            len(members) != 2
            or len(provenances) != 1
            or any(
                compute_provisioning_provenance(instance) is None
                for instance, _ in members.values()
            )
        ):
            raise RuntimeError("Former VM-HA Compute provenance is incomplete or mixed")
        self._former_vm_ha_candidate_provenance = provenances.pop()
        return {name: public_ip for name, (_, public_ip) in members.items()}

    @property
    def former_vm_ha_candidate_provenance(self) -> FormerVMHAProvenance | None:
        return self._former_vm_ha_candidate_provenance

    def discover_former_vm_ha_members(
        self,
        spec: GatewayGroupSpec,
        *,
        legacy_identities: t.Mapping[str, LegacyVMHAIdentity | None] | None = None,
        lifecycle_state: VMHALifecycleState | None = None,
    ) -> dict[str, str]:
        """Discover both former HA members independently of the new member count."""

        self._former_vm_ha_snapshot = None
        self._former_vm_ha_evidence = None
        if spec.vm_ha is not None or not self.project_id:
            return {}
        client = self._get_client()
        if client is None:
            raise RuntimeError("Former VM-HA discovery requires the Nebius SDK")
        classified = self._classify_former_vm_ha_evidence(
            client,
            spec,
            legacy_identities=legacy_identities,
            lifecycle_state=lifecycle_state,
        )
        if classified is None:
            if self._former_vm_ha_candidate_provenance is not None:
                raise RuntimeError("Former VM-HA candidate evidence is not authoritative")
            return {}
        members, evidence = classified
        if (
            self._former_vm_ha_candidate_provenance is not None
            and evidence.provenance is not self._former_vm_ha_candidate_provenance
        ):
            raise RuntimeError("Former VM-HA provenance changed during classification")
        if self._former_vm_ha_lifecycle != lifecycle_state:
            raise RuntimeError("Former VM-HA lifecycle state changed during classification")
        self._former_vm_ha_snapshot = members
        self._former_vm_ha_evidence = evidence
        return {name: public_ip for name, (_, public_ip) in members.items()}

    def verify_former_vm_ha_member_snapshot(
        self,
        spec: GatewayGroupSpec,
        expected: t.Mapping[str, str],
        *,
        legacy_identities: t.Mapping[str, LegacyVMHAIdentity | None] | None = None,
        lifecycle_state: VMHALifecycleState | None = None,
    ) -> None:
        """Re-read every former Compute identity immediately before teardown."""

        snapshot = self._former_vm_ha_snapshot
        evidence = self._former_vm_ha_evidence
        if (
            snapshot is None
            or {name: public_ip for name, (_, public_ip) in snapshot.items()} != dict(expected)
            or evidence is None
        ):
            raise RuntimeError("Former VM-HA discovery snapshot is unavailable or stale")
        client = self._get_client()
        if client is None:
            raise RuntimeError("Former VM-HA identity recheck requires the Nebius SDK")
        if evidence.provenance is FormerVMHAProvenance.LEGACY_RUNTIME and legacy_identities is None:
            raise RuntimeError(
                "Former VM-HA legacy runtime evidence must be re-read immediately before teardown"
            )
        if evidence.provenance is FormerVMHAProvenance.LIFECYCLE_STATE and (
            lifecycle_state is None
            or self._former_vm_ha_lifecycle is None
            or not lifecycle_state.has_same_identity(self._former_vm_ha_lifecycle)
            or (
                lifecycle_state.status is not self._former_vm_ha_lifecycle.status
                and not (
                    self._former_vm_ha_lifecycle.status
                    in {VMHALifecycleStatus.ACTIVATING, VMHALifecycleStatus.ACTIVE}
                    and lifecycle_state.status is VMHALifecycleStatus.REMOVAL_IN_PROGRESS
                )
            )
        ):
            raise RuntimeError("Former VM-HA lifecycle state is unavailable or stale")
        if evidence.provenance is FormerVMHAProvenance.LIFECYCLE_STATE:
            assert lifecycle_state is not None
            self._former_vm_ha_lifecycle = lifecycle_state
        current = self._classify_former_vm_ha_evidence(
            client,
            spec,
            legacy_identities=legacy_identities,
            lifecycle_state=lifecycle_state,
        )
        if current is None or current[1] != evidence:
            raise RuntimeError("Former VM-HA allocation or member evidence changed")
        if {name: public_ip for name, (_, public_ip) in current[0].items()} != dict(expected):
            raise RuntimeError("Former VM-HA member addresses changed")
        self._require_vm_ha_member_snapshot(client, replace(spec, instance_count=2), snapshot)
        final = self._classify_former_vm_ha_evidence(
            client,
            spec,
            legacy_identities=legacy_identities,
            lifecycle_state=lifecycle_state,
        )
        if final is None or final[1] != evidence:
            raise RuntimeError("Former VM-HA allocation or member evidence changed")

    def former_vm_ha_lifecycle_state(self, spec: GatewayGroupSpec) -> VMHALifecycleState:
        """Adopt the exact classified cloud snapshot into a durable selector."""

        evidence = self._former_vm_ha_evidence
        snapshot = self._former_vm_ha_snapshot
        if not self.project_id or evidence is None or snapshot is None:
            raise RuntimeError("Former VM-HA lifecycle adoption requires classified evidence")
        members: list[VMHALifecycleMember] = []
        for index, identity in enumerate(evidence.members):
            name, compute_id, network_interface_name, node_id, role = identity
            observed = snapshot.get(name)
            if observed is None:
                raise RuntimeError("Former VM-HA lifecycle adoption snapshot is incomplete")
            members.append(
                VMHALifecycleMember(
                    instance_index=index,
                    instance_name=name,
                    node_id=node_id,
                    role=role,
                    compute_id=compute_id,
                    network_interface_name=network_interface_name,
                    public_ip=observed[1],
                )
            )
        return VMHALifecycleState(
            status=VMHALifecycleStatus.ACTIVE,
            project_id=self.project_id,
            gateway_name=spec.name,
            cluster_id=evidence.cluster_id,
            allocation_id=evidence.allocation_id,
            allocation_name=evidence.allocation_name,
            members=t.cast(tuple[VMHALifecycleMember, VMHALifecycleMember], tuple(members)),
        )

    def verify_vm_ha_existing_identities(
        self,
        existing: t.Mapping[str, str],
        *,
        policy: SSHTrustPolicy | None = None,
        username: str = "ubuntu",
        probe_timeout: float = 10.0,
    ) -> None:
        """Verify every existing member's exact pin without changing remote state."""

        from .vm_ha_cloud import vm_ha_observation_remaining

        if not math.isfinite(probe_timeout) or probe_timeout <= 0:
            raise ValueError("VM-HA SSH probe timeout must be finite and positive")
        selected_policy = policy or self._ssh_policy
        if selected_policy is None:
            raise RuntimeError("VM-HA existing-member verification requires an SSH policy")
        for name, public_ip in existing.items():
            client_auth = self._require_ssh_client_auth()
            ssh_base = build_openssh_base_command(
                key_path=self._management_key_path if client_auth is None else None,
                client_auth=client_auth,
                connect_timeout=max(1, min(5, math.ceil(probe_timeout))),
                policy=selected_policy,
                hostname=name,
            )
            ssh_base.extend(["-o", "BatchMode=yes"])
            try:
                result = subprocess.run(
                    ssh_base + [f"{username}@{public_ip}", "true"],
                    capture_output=True,
                    timeout=min(probe_timeout, vm_ha_observation_remaining(default=probe_timeout)),
                )
                vm_ha_observation_remaining(default=probe_timeout)
            except Exception as error:
                raise RuntimeError(
                    f"Existing VM-HA member {name} is unreachable before cloud mutation"
                ) from error
            if result.returncode == 0:
                continue
            detail = result.stderr.decode(errors="replace").lower()
            if (
                "host key verification failed" in detail
                or "remote host identification has changed" in detail
            ):
                from .recovery import SSHAccessFailure, ssh_failure_code

                raise SSHAccessFailure(ssh_failure_code(detail))
            if "permission denied" in detail:
                from .recovery import SSHAccessFailure

                raise SSHAccessFailure("ssh-client-authentication-failed")
            raise RuntimeError(f"Existing VM-HA member {name} is unreachable before cloud mutation")

    def verify_ordinary_existing_identities(
        self,
        existing: t.Mapping[str, str],
        *,
        policy: SSHTrustPolicy | None = None,
        username: str = "ubuntu",
        probe_timeout: float = 10.0,
    ) -> None:
        """Verify retained ordinary gateway pins without changing remote state."""

        try:
            self.verify_vm_ha_existing_identities(
                existing,
                policy=policy,
                username=username,
                probe_timeout=probe_timeout,
            )
        except RuntimeError as error:
            message = str(error)
            if "existing VM-HA member" in message:
                message = message.replace("existing VM-HA member", "existing gateway VM")
            raise RuntimeError(message) from error

    def _wait_for_vm_ha_member_ssh(
        self,
        name: str,
        public_ip: str,
        *,
        username: str,
        timeout: float = 300,
        progress_callback: t.Callable[[], None] | None = None,
    ) -> None:
        """Wait until one newly created, pinned member accepts management SSH."""

        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("VM-HA SSH readiness timeout must be finite and positive")
        deadline = time.monotonic() + timeout
        last_error: RuntimeError | None = None
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(
                    f"Replacement VM-HA member {name} did not reach pinned SSH readiness"
                ) from last_error
            try:
                self.verify_vm_ha_existing_identities(
                    {name: public_ip},
                    username=username,
                    probe_timeout=min(10.0, remaining),
                )
                return
            except RuntimeError as error:
                from .recovery import SSHAccessFailure

                if isinstance(error, SSHAccessFailure) and error.code in {
                    "ssh-host-key-changed",
                    "ssh-host-key-unverified",
                }:
                    raise
                if "identity verification failed" in str(error).lower():
                    raise
                last_error = error
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(
                    f"Replacement VM-HA member {name} did not reach pinned SSH readiness"
                ) from last_error
            time.sleep(min(5.0, remaining))
            if progress_callback is not None:
                progress_callback()

    def wait_for_vm_ha_member_ssh(
        self,
        name: str,
        public_ip: str,
        *,
        username: str,
        timeout: float = 300,
        progress_callback: t.Callable[[], None] | None = None,
    ) -> None:
        """Wait for one exact pinned VM-HA management endpoint."""

        self._wait_for_vm_ha_member_ssh(
            name,
            public_ip,
            username=username,
            timeout=timeout,
            progress_callback=progress_callback,
        )

    @staticmethod
    def _render_gateway_ssh_enrollment_cloud_init(
        cloud_init: str,
        identity: t.Any,
        provisioning_marker: str | None = None,
    ) -> str:
        write_files_anchor = "write_files:\n"
        sshd_anchor = "            Port 22\n"
        cloud_config_anchor = "#cloud-config\n"
        if cloud_init.count(write_files_anchor) != 1:
            raise RuntimeError("Gateway cloud-init must contain exactly one write_files anchor")
        if cloud_init.count(sshd_anchor) != 1:
            raise RuntimeError("Gateway cloud-init must contain exactly one sshd HostKey anchor")
        rendered = cloud_init
        if provisioning_marker is not None:
            if cloud_init.count(cloud_config_anchor) != 1 or "\n" in provisioning_marker:
                raise RuntimeError(
                    "VM-HA cloud-init must contain one safe provisioning marker anchor"
                )
            rendered = rendered.replace(
                cloud_config_anchor,
                cloud_config_anchor + PROVISIONING_MARKER_PREFIX + provisioning_marker + "\n",
                1,
            )
        rendered = rendered.replace(
            write_files_anchor, write_files_anchor + identity.cloud_init_entries(), 1
        ).replace(sshd_anchor, sshd_anchor + f"            HostKey {VM_HA_SSH_HOST_KEY_PATH}\n", 1)
        require_cloud_init_size(rendered)
        return rendered

    def _prepare_gateway_ssh_enrollment_cloud_inits(
        self,
        spec: GatewayGroupSpec,
        local_prefixes: list[str] | None,
        existing_names: set[str],
        recreate: bool,
    ) -> dict[str, str]:
        if self._ssh_policy is None:
            raise RuntimeError("Gateway provisioning requires a validated immutable SSH policy")
        rendered: dict[str, str] = {}
        for index in range(spec.instance_count):
            name = f"{spec.name}-{index}"
            if name in existing_names and not recreate:
                continue
            base = self._build_cloud_init(
                ssh_key=spec.vm_spec.get("ssh_public_key"),
                local_prefixes=local_prefixes,
                vm_ha=spec.vm_ha is not None,
                ingress=spec.ingress_policies[index],
            )
            rendered[name] = self._render_gateway_ssh_enrollment_cloud_init(
                base,
                self._ssh_policy.identity_for(name),
                render_provisioning_marker(spec, index) if spec.vm_ha is not None else None,
            )
        return rendered

    def _collect_preserved_allocations(self, existing: list[t.Any]) -> dict[str, list[str]]:
        preserved_allocations: dict[str, list[str]] = {}
        if not existing:
            return preserved_allocations

        print(
            f"[VMManager] Querying allocations from {len(existing)} existing VMs for preservation..."
        )
        for inst in existing:
            vm_name = inst.name or None
            if not vm_name:
                continue
            allocs = self.get_vm_allocations(vm_name)
            if not allocs:
                continue
            alloc_ids = [alloc_id for _, alloc_id in sorted(allocs, key=lambda x: x[0])]
            preserved_allocations[vm_name] = alloc_ids
            print(f"[VMManager] Preserved allocations for {vm_name}: {alloc_ids}")
        return preserved_allocations

    def _instance_exists(self, client: CloudServices, inst_name: str) -> bool:
        return self._get_vm_by_name(client, inst_name) is not None

    @staticmethod
    def _normalize_disk_type(disk_type: t.Any) -> str:
        try:
            dt = str(disk_type).upper()
            if dt in {
                "NETWORK_SSD",
                "NETWORK_HDD",
                "NETWORK_SSD_NON_REPLICATED",
                "NETWORK_SSD_IO_M3",
            }:
                return dt
            if dt in {"SSD", "NVME"}:
                return "NETWORK_SSD"
            if dt == "HDD":
                return "NETWORK_HDD"
        except Exception:
            pass
        return "NETWORK_SSD"

    def _build_vm_provisioning_config(
        self,
        client: CloudServices,
        spec: GatewayGroupSpec,
        local_prefixes: list[str] | None,
    ) -> VMProvisioningConfig:
        if spec.security_group_ids:
            from .security_groups import validate_groups

            _, network_id, _ = self._resolve_gateway_network(client, spec, strict=True)
            validate_groups(client, network_id, spec.security_group_ids)

        subnet_id = self._ensure_vpngw_subnet(client, spec)
        self._ensure_vpngw_route_table(client, subnet_id)

        ssh_key = spec.vm_spec.get("ssh_public_key")
        cloud_init = self._build_cloud_init(
            ssh_key=ssh_key,
            local_prefixes=local_prefixes,
            vm_ha=spec.vm_ha is not None,
            ingress=spec.ingress_policies[0],
        )

        return self._resolved_vm_provisioning_config(spec, subnet_id, cloud_init)

    def _resolved_vm_provisioning_config(
        self, spec: GatewayGroupSpec, subnet_id: str | None, cloud_init: str
    ) -> VMProvisioningConfig:
        """Render a frozen resource specification from already selected inputs."""
        num_nics = int(spec.vm_spec.get("num_nics", 1))
        if num_nics > 1:
            print(
                f"[VMManager] WARNING: num_nics={num_nics} but current platform only supports 1 NIC. Using num_nics=1."
            )
            num_nics = 1

        return VMProvisioningConfig(
            security_group_ids=spec.security_group_ids,
            subnet_id=subnet_id,
            num_nics=num_nics,
            platform=spec.vm_spec.get("platform") or "cpu-d3",
            preset=spec.vm_spec.get("preset"),
            boot_image=spec.vm_spec.get("disk_boot_image")
            or spec.vm_spec.get("image_family")
            or "ubuntu24.04-driverless",
            disk_gb=spec.vm_spec.get("disk_gb", 200),
            disk_type=self._normalize_disk_type(spec.vm_spec.get("disk_type", "network_ssd")),
            disk_block_bytes=spec.vm_spec.get("disk_block_bytes", 4096),
            cloud_init=cloud_init,
        )

    @staticmethod
    def _resource_id(resource: Observed | None) -> str | None:
        return None if resource is None else resource.id or None

    @staticmethod
    def _sync_operation(op: t.Any) -> None:
        try:
            wait_workstation(op)
        except (MissingCompletionInterface, OperationIdentityError):
            raise
        except Exception as error:
            raise RuntimeError("Cloud operation did not complete successfully") from error

    def _sync_vm_ha_operation(self, operation: t.Any, *, target_id: str | None = None) -> None:
        """Synchronize an HA mutation without swallowing SDK ambiguity."""
        journal = self._vm_ha_journal
        effect: str | None = None
        if journal is not None and journal.state.transaction is not None:
            effect = journal.state.transaction.pending_effect
            cloud_operation_id = accepted_id(operation)
            if not effect or not cloud_operation_id:
                raise RuntimeError("VM-HA mutation returned no durable operation identity")
            journal.record_cloud_operation(effect, cloud_operation_id)
        if effect is None:
            wait_vm_ha_operation(operation)
            return
        self._settle_vm_ha_operation(effect, operation, target_id=target_id)

    def _settle_vm_ha_operation(
        self, effect: str, operation: t.Any, *, target_id: str | None
    ) -> None:
        wait_vm_ha_operation(operation)
        if operation_outcome(operation, resource_id=target_id) is not OperationOutcome.SUCCEEDED:
            raise RuntimeError("VM-HA accepted cloud operation did not succeed")
        resource_id = accepted_resource_id(operation)
        if not resource_id:
            raise RuntimeError("VM-HA accepted operation has no resource identity")
        self._vm_ha_accepted_resource_ids[effect] = resource_id

    @staticmethod
    def _resource_state(resource: ObservedDisk | None) -> str | None:
        # Historical ``status.status`` lookup; the supported disk schema has
        # ``status.state`` instead, so this is ``None`` there.
        state = resource.legacy_status if resource is not None else None
        return str(state) if state else None

    def _get_disk_by_name_from_client(
        self, cloud: CloudServices, disk_name: str
    ) -> ObservedDisk | None:
        if not self.project_id:
            raise RuntimeError("Boot disk lookup requires the exact-name SDK API")
        try:
            return cloud.compute.get_disk_by_name(
                project_id=self.project_id, name=disk_name, policy=WORKSTATION_EXACT_READ
            )
        except NebiusIdentityError:
            raise RuntimeError(f"Boot disk {disk_name!r} returned an inexact identity") from None
        except Exception as error:
            raise RuntimeError(f"Boot disk {disk_name!r} could not be classified") from error

    def _lookup_boot_disk_id(self, cloud: CloudServices, disk_name: str) -> str | None:
        disk_obj = self._get_disk_by_name_from_client(cloud, disk_name)
        return self._resource_id(disk_obj) or None

    def _resolve_existing_boot_disk_id(self, cloud: CloudServices, disk_name: str) -> str | None:
        disk_obj = self._get_disk_by_name_from_client(cloud, disk_name)
        disk_id = self._resource_id(disk_obj)
        if not disk_id:
            return None

        disk_state = self._resource_state(disk_obj)
        if disk_state and "DELET" in disk_state.upper():
            print(
                f"[VMManager] Disk {disk_name} is in state {disk_state}, waiting for deletion to complete..."
            )
            max_wait = 60
            wait_interval = 5
            for wait_attempt in range(max_wait // wait_interval):
                time.sleep(wait_interval)
                disk_obj = self._get_disk_by_name_from_client(cloud, disk_name)
                if disk_obj is None:
                    print(
                        f"[VMManager] Disk deletion complete after {(wait_attempt + 1) * wait_interval}s"
                    )
                    return None
                disk_state = self._resource_state(disk_obj)
                if disk_state and "DELET" in disk_state.upper():
                    print(f"[VMManager] Still deleting... ({(wait_attempt + 1) * wait_interval}s)")
                    continue
                print(f"[VMManager] Disk state changed to {disk_state}")
                return self._resource_id(disk_obj)

            print("[VMManager] Timeout waiting for disk deletion, will retry creation")
            return None

        print(f"[VMManager] Found existing disk {disk_name} id={disk_id}")
        return disk_id

    def _resolve_boot_image_id(
        self,
        client: CloudServices,
        spec: GatewayGroupSpec,
        provisioning: VMProvisioningConfig,
    ) -> str | None:
        image_id = spec.vm_spec.get("image_id") or None
        if image_id or not provisioning.boot_image:
            return image_id

        routing_code = None
        if self.project_id and self.project_id.startswith("project-"):
            routing_code = self.project_id.split("-")[1][:3]

        parents_to_try: list[str | None] = []
        if routing_code:
            parents_to_try.append(f"project-{routing_code}public-images")
        parents_to_try.extend([None, "project-u00public-images"])

        for parent in parents_to_try:
            try:
                image = client.compute.get_latest_image_by_family(
                    family=provisioning.boot_image,
                    parent_id=parent,
                    policy=WORKSTATION_EXACT_READ,
                )
            except Exception:
                continue
            candidate_id = image.id
            if routing_code and not candidate_id.startswith(f"computeimage-{routing_code}"):
                continue
            return candidate_id

        return None

    def _build_boot_disk_create_request(
        self,
        disk_name: str,
        provisioning: VMProvisioningConfig,
        image_id: str,
    ) -> PreparedRequest:
        return compute_requests.boot_disk(
            project=self.project_id or "",
            name=disk_name,
            image_id=image_id,
            labels={
                "nebius-vpngw-member": disk_name.removesuffix("-boot"),
                "nebius-vpngw-resource-role": "boot",
            },
            size_gib=provisioning.disk_gb,
            disk_type=provisioning.disk_type,
            block_bytes=provisioning.disk_block_bytes,
        )

    def _begin_vm_ha_boot_disk(
        self,
        client: CloudServices,
        spec: GatewayGroupSpec,
        provisioning: VMProvisioningConfig,
        disk_name: str,
        effect: str,
        *,
        bound_disk: str | None = None,
    ) -> tuple[str | None, PreparedRequest | None]:
        """Bind the resolved image and exact request before the first submission."""
        journal = self._vm_ha_journal
        if journal is None or journal.state.transaction is None:
            raise RuntimeError("VM-HA boot disk creation requires a lifecycle transaction")
        transaction = journal.state.transaction
        bindings = dict(transaction.resource_bindings)
        prefix = f"disk-intent:{journal.effect_operation_id(effect)}:"
        image_key, digest_key = prefix + "image", prefix + "sha256"
        image_id = bindings.get(image_key)
        initial = None
        request = None
        if (
            not bound_disk
            and effect not in transaction.completed_effects
            and not self._vm_ha_effect_has_accepted_operation(effect)
        ):
            if transaction.pending_effect == effect:
                if not image_id or spec.vm_spec.get("image_id") not in (None, "", image_id):
                    raise RuntimeError("VM-HA boot disk request lacks its original image")
            else:
                image_id = self._resolve_boot_image_id(client, spec, provisioning)
                if not image_id:
                    raise RuntimeError("VM-HA boot image could not be resolved")
            request = self._build_boot_disk_create_request(disk_name, provisioning, image_id)
            if transaction.pending_effect == effect:
                if bindings.get(digest_key) != request.sha256:
                    raise RuntimeError("VM-HA boot disk request differs from the original intent")
            else:
                initial = {image_key: image_id, digest_key: request.sha256}

        key = self._begin_vm_ha_effect(
            effect,
            read_created=lambda cloud: self._read_vm_ha_created_disk(
                cloud, disk_name, spec, provisioning, image_id=image_id
            ),
            initial_bindings=initial,
        )
        return key, request

    def _submit_boot_disk_create(
        self,
        cloud: CloudServices,
        create_request: t.Any,
        disk_name: str,
        operation_id: str | None = None,
    ) -> str | None:
        operation = cloud.operations.submit(
            create_request,
            **(
                vm_ha_request_kwargs(operation_id)
                if operation_id
                else self._idempotency_kwargs(operation_id)
            ),
        )
        if operation_id:
            self._sync_vm_ha_operation(operation)
            disk_id = accepted_resource_id(operation)
            if disk_id:
                return disk_id
        else:
            self._sync_operation(operation)
        return self._lookup_boot_disk_id(cloud, disk_name)

    def _wait_for_boot_disk_deletion(self, cloud: CloudServices, disk_name: str) -> bool:
        if not self.project_id:
            return False

        max_wait = 60
        wait_interval = 5
        for wait_attempt in range(max_wait // wait_interval):
            time.sleep(wait_interval)
            if self._get_disk_by_name_from_client(cloud, disk_name) is not None:
                print(
                    f"[VMManager] Disk still exists, waiting... ({(wait_attempt + 1) * wait_interval}s)"
                )
                continue
            print("[VMManager] Disk deletion complete, retrying creation...")
            return True

        print("[VMManager] Timeout waiting for disk deletion to complete")
        return False

    def _read_vm_ha_created_disk(
        self,
        client: CloudServices,
        disk_name: str,
        spec: GatewayGroupSpec,
        provisioning: VMProvisioningConfig,
        *,
        image_id: str | None = None,
    ) -> str:
        named = self._get_ha_disk_by_name(client, disk_name)
        disk_id = self._resource_id(named)
        if not disk_id:
            raise RuntimeError("VM-HA disk operation history needs a visible boot disk")
        disk = self._get_disk_by_id(client, disk_id)
        pinned_image = image_id or spec.vm_spec.get("image_id")
        if (
            disk is None
            or disk.id != disk_id
            or disk.name != disk_name
            or disk.parent_id != self.project_id
            or disk.state != "READY"
            or disk.type != provisioning.disk_type
            or disk.size_bytes != provisioning.disk_gb * 1024**3
            or disk.block_size_bytes != provisioning.disk_block_bytes
            or not disk.source_image_id
            or (pinned_image and disk.source_image_id != pinned_image)
            or disk.read_write_attachment
            or disk.read_only_attachments
        ):
            raise RuntimeError("VM-HA disk operation history target has a foreign resource shape")
        return disk_id

    def _ensure_boot_disk(
        self,
        client: CloudServices,
        spec: GatewayGroupSpec,
        inst_name: str,
        provisioning: VMProvisioningConfig,
        recreate: bool,
    ) -> str:
        boot_disk_name = f"{inst_name}-boot"
        boot_disk_id = None
        effect = f"provision-{inst_name}-boot-disk"
        binding_key = f"disk:{inst_name}"
        operation_id = None
        create_request = None
        if spec.vm_ha is not None:
            operation_id, create_request = self._begin_vm_ha_boot_disk(
                client,
                spec,
                provisioning,
                boot_disk_name,
                effect,
                bound_disk=self._vm_ha_resource_binding(binding_key),
            )
        expected_disk_id = self._vm_ha_creation_identity(effect, binding_key)

        if expected_disk_id:
            disk = self._get_disk_by_id(client, expected_disk_id)
            if (
                disk is None
                or disk.id != expected_disk_id
                or disk.name != boot_disk_name
                or disk.state.rsplit(".", 1)[-1].upper() in {"DELETING", "DELETED"}
            ):
                raise RuntimeError(f"VM-HA boot disk identity changed for {inst_name}")
            boot_disk_id = disk.id
        elif not recreate and spec.vm_ha is None:
            boot_disk_id = self._resolve_existing_boot_disk_id(client, boot_disk_name)

        if not boot_disk_id:
            print(
                f"[VMManager] Creating boot disk {boot_disk_name} (project_id={self.project_id}) ..."
            )
            if spec.vm_ha is None:
                image_id = self._resolve_boot_image_id(client, spec, provisioning)
                if not image_id:
                    raise RuntimeError(
                        f"[VMManager] Unable to resolve image id for family '{provisioning.boot_image}'. "
                        "Ensure the image family exists or provide vm_spec.image_id."
                    )
                create_request = self._build_boot_disk_create_request(
                    boot_disk_name, provisioning, image_id
                )
            if create_request is None:
                raise RuntimeError("VM-HA boot disk request has no approved creation intent")
            try:
                boot_disk_id = self._submit_boot_disk_create(
                    client,
                    create_request,
                    boot_disk_name,
                    operation_id,
                )
            except Exception as error:
                message = str(error)
                print(f"[VMManager] Disk create exception: {message}")
                if self._vm_ha_effect_has_accepted_operation(effect):
                    raise
                already_exists = failure_kind(error) is FailureKind.ALREADY_EXISTS
                if already_exists and spec.vm_ha is not None:
                    raise RuntimeError(
                        "VM-HA boot disk name is occupied without proven ownership"
                    ) from error
                if already_exists and recreate:
                    print(
                        f"[VMManager] Disk {boot_disk_name} still exists (likely deleting), waiting for deletion to complete..."
                    )
                    if self._wait_for_boot_disk_deletion(client, boot_disk_name):
                        try:
                            boot_disk_id = self._submit_boot_disk_create(
                                client,
                                create_request,
                                boot_disk_name,
                                operation_id,
                            )
                        except Exception as retry_error:
                            raise RuntimeError(
                                f"Boot disk {boot_disk_name!r} creation retry failed"
                            ) from retry_error
                elif already_exists and not recreate:
                    print("[VMManager] Disk already exists, refetching ID...")
                    boot_disk_id = self._lookup_boot_disk_id(client, boot_disk_name)
                else:
                    raise RuntimeError(f"Boot disk {boot_disk_name!r} creation failed") from error

        if not boot_disk_id:
            raise RuntimeError(f"Boot disk {boot_disk_name!r} has no authoritative identity")

        if spec.vm_ha is not None:
            self._complete_vm_ha_effect(
                effect,
                resource_updates={binding_key: boot_disk_id},
            )
        return boot_disk_id

    @staticmethod
    def _desired_public_ips(
        spec: GatewayGroupSpec,
        instance_index: int,
        num_nics: int,
    ) -> list[str]:
        if not spec.external_ips or instance_index >= len(spec.external_ips):
            return []
        instance_ips = spec.external_ips[instance_index] or []
        if not isinstance(instance_ips, list):
            return []
        return [ip for ip in instance_ips[:num_nics] if ip]

    def _get_allocation_by_name(
        self,
        cloud: CloudServices,
        alloc_name: str,
        *,
        strict: bool = False,
    ) -> ObservedAllocation | None:
        if cloud is None:
            raise RuntimeError("Public allocation lookup requires the exact-name SDK API")
        try:
            return cloud.vpc.get_allocation_by_name(
                project_id=self.project_id or "",
                name=alloc_name,
                policy=WORKSTATION_EXACT_READ,
            )
        except NebiusIdentityError:
            raise RuntimeError(
                f"Public allocation {alloc_name!r} returned an inexact identity"
            ) from None
        except Exception as error:
            raise RuntimeError(
                f"Public allocation {alloc_name!r} could not be classified"
            ) from error

    def _get_allocation_by_id(
        self, cloud: CloudServices, allocation_id: str
    ) -> ObservedAllocation | None:
        if cloud is None:
            raise RuntimeError("Public allocation lookup requires the exact-ID SDK API")
        try:
            allocation = cloud.vpc.get_allocation(
                allocation_id=allocation_id, policy=WORKSTATION_EXACT_READ
            )
        except NebiusIdentityError:
            raise RuntimeError("Public allocation lookup returned an inexact identity") from None
        except Exception as error:
            if failure_kind(error) is FailureKind.NOT_FOUND:
                return None
            raise RuntimeError("Public allocation identity could not be classified") from error
        if allocation.parent_id != (self.project_id or ""):
            raise RuntimeError("Public allocation lookup returned an inexact identity")
        return allocation

    @staticmethod
    def _allocation_name(alloc_obj: ObservedAllocation, fallback: str | None = None) -> str:
        return alloc_obj.name or alloc_obj.id or fallback or "allocation"

    @staticmethod
    def _allocation_is_transitional(state: str | None) -> bool:
        return bool(
            state and any(token in state.lower() for token in ("delet", "releas", "pending"))
        )

    @t.overload
    def _hydrate_allocation(
        self, cloud: CloudServices, alloc_obj: ObservedAllocation
    ) -> ObservedAllocation: ...

    @t.overload
    def _hydrate_allocation(
        self, cloud: CloudServices, alloc_obj: ObservedAllocation | None
    ) -> ObservedAllocation | None: ...

    def _hydrate_allocation(
        self, cloud: CloudServices, alloc_obj: ObservedAllocation | None
    ) -> ObservedAllocation | None:
        if cloud is None or alloc_obj is None:
            return alloc_obj
        alloc_id = self._resource_id(alloc_obj)
        if not alloc_id:
            return alloc_obj
        return self._get_allocation_by_id(cloud, alloc_id) or alloc_obj

    def _resolve_known_allocation_ip(
        self, cloud: CloudServices, alloc_obj: ObservedAllocation | None
    ) -> str | None:
        if alloc_obj is None:
            return None
        alloc_obj = self._hydrate_allocation(cloud, alloc_obj)
        alloc_ip = self._allocation_ip_from_obj(alloc_obj)
        if alloc_ip:
            return alloc_ip
        alloc_id = self._resource_id(alloc_obj)
        if alloc_id:
            return self._normalize_ip_value(self.get_allocation_ip(alloc_id))
        return None

    def _validate_requested_public_allocation(
        self,
        cloud: CloudServices,
        alloc_obj: t.Any,
        *,
        desired_ip: str,
        alloc_name: str,
        require_resolved_ip: bool,
        expected_attachment: tuple[str, str] | None = None,
    ) -> t.Any:
        alloc_obj = self._hydrate_allocation(cloud, alloc_obj)
        resolved_ip = self._resolve_known_allocation_ip(cloud, alloc_obj)
        actual_name = self._allocation_name(alloc_obj, alloc_name)

        if require_resolved_ip and not resolved_ip:
            raise RuntimeError(
                f"Public IP allocation {actual_name} exists, but its IP could not be resolved to "
                f"confirm the requested external_ips value {desired_ip}."
            )
        if resolved_ip and resolved_ip != desired_ip:
            raise RuntimeError(
                f"Public IP allocation {actual_name} has IP {resolved_ip}, but "
                f"external_ips requested {desired_ip}."
            )
        if self._allocation_is_attached(alloc_obj):
            assignment = alloc_obj.interface
            observed_attachment = (
                (assignment.instance_id, assignment.name) if assignment is not None else ("", "")
            )
            if expected_attachment is None or observed_attachment != expected_attachment:
                raise RuntimeError(
                    f"Requested public IP allocation {desired_ip} ({actual_name}) is already "
                    "attached to another resource. Detach it before using it in "
                    "gateway_group.external_ips."
                )
        return alloc_obj

    def _require_public_allocation_in_gateway_subnet(
        self,
        cloud: CloudServices,
        alloc_obj: t.Any,
        target_subnet_id: str | None,
        desired_ip: str | None,
    ) -> t.Any:
        if not alloc_obj or not target_subnet_id:
            return alloc_obj

        alloc_obj = self._hydrate_allocation(cloud, alloc_obj)
        if alloc_obj is None or not alloc_obj.public:
            return alloc_obj

        current_subnet_id = alloc_obj.requested_subnet_id
        if not current_subnet_id or current_subnet_id == target_subnet_id:
            if current_subnet_id == target_subnet_id:
                print(f"[VMManager] Allocation {desired_ip} already in the gateway subnet")
            return alloc_obj

        raise RuntimeError(
            f"Public IP allocation {alloc_obj.name or alloc_obj.id} is bound to subnet {current_subnet_id} "
            f"and cannot be moved to gateway subnet {target_subnet_id}. "
            "Nebius marks public allocation subnet binding as immutable. "
            "Options: (1) deploy the gateway in the original subnet/network so the IP matches, "
            "or (2) remove the IP from external_ips to allow a new allocation, "
            "or (3) release the old allocation and re-request the same IP in the gateway subnet "
            "(best effort only)."
        )

    def _validate_vm_ha_public_allocation(
        self,
        cloud: CloudServices,
        alloc_obj: t.Any,
        *,
        alloc_name: str,
        subnet_id: str,
        desired_ip: str,
        require_name: bool = True,
    ) -> t.Any:
        """Validate an exact unattached allocation selected by address or create name."""

        alloc_obj = self._hydrate_allocation(cloud, alloc_obj)
        if (
            alloc_obj is None
            or (require_name and self._allocation_name(alloc_obj) != alloc_name)
            or alloc_obj.parent_id != (self.project_id or "")
            or not alloc_obj.public
            or alloc_obj.requested_subnet_id != subnet_id
        ):
            raise RuntimeError(f"VM-HA public allocation {alloc_name} has a foreign resource shape")
        state = self._allocation_state(alloc_obj)
        if not state or state.rsplit(".", 1)[-1].upper() != "ALLOCATED":
            raise RuntimeError(f"VM-HA public allocation {alloc_name} is not stably allocated")
        return self._validate_requested_public_allocation(
            cloud,
            alloc_obj,
            desired_ip=desired_ip,
            alloc_name=alloc_name,
            require_resolved_ip=True,
        )

    def _find_requested_public_allocation(
        self,
        cloud: CloudServices,
        alloc_name: str,
        desired_ip: str,
        allocations_by_ip: dict[str, t.Any] | None = None,
        *,
        strict: bool = False,
        expected_attachment: tuple[str, str] | None = None,
    ) -> tuple[t.Any | None, dict[str, t.Any]]:
        normalized_ip = self._normalize_ip_value(desired_ip)
        if not normalized_ip:
            return None, allocations_by_ip or {}

        mapping = allocations_by_ip or {}
        alloc_obj = mapping.get(normalized_ip)
        if alloc_obj is None and cloud is not None:
            mapping = self._list_allocations_by_ip(cloud, fail_closed=strict)
            alloc_obj = mapping.get(normalized_ip)

        if alloc_obj is not None:
            alloc_obj = self._hydrate_allocation(cloud, alloc_obj)
            state = self._allocation_state(alloc_obj)
            if cloud is not None and self._allocation_is_transitional(state):
                mapping = self._wait_for_allocation_release(
                    cloud,
                    normalized_ip,
                    fail_closed=strict,
                )
                alloc_obj = mapping.get(normalized_ip)
                alloc_obj = self._hydrate_allocation(cloud, alloc_obj)
            if alloc_obj is not None:
                alloc_obj = self._validate_requested_public_allocation(
                    cloud,
                    alloc_obj,
                    desired_ip=normalized_ip,
                    alloc_name=alloc_name,
                    require_resolved_ip=False,
                    expected_attachment=expected_attachment,
                )
                return alloc_obj, mapping

        by_name = self._get_allocation_by_name(cloud, alloc_name, strict=strict)
        if by_name is None:
            return None, mapping

        by_name = self._validate_requested_public_allocation(
            cloud,
            by_name,
            desired_ip=normalized_ip,
            alloc_name=alloc_name,
            require_resolved_ip=True,
            expected_attachment=expected_attachment,
        )
        return by_name, mapping

    def _create_public_allocation_via_client(
        self,
        cloud: CloudServices,
        alloc_name: str,
        subnet_id: str,
        desired_ip: str | None,
        operation_id: str | None = None,
    ) -> t.Any | None:
        try:
            request = create_allocation_request(
                self.project_id or "", alloc_name, subnet_id, public=True, cidr=desired_ip or "/32"
            )
            options = (
                vm_ha_request_kwargs(operation_id)
                if operation_id
                else self._idempotency_kwargs(operation_id)
            )
            operation = cloud.operations.submit(request, **options)
            if operation_id:
                self._sync_vm_ha_operation(operation)
            else:
                self._sync_operation(operation)
            # SDK operations carry no result resource; reread the exact name.
            return self._get_allocation_by_name(cloud, alloc_name)
        except OperationIdentityError:
            raise
        except Exception as e:
            print(f"[VMManager] allocation create via client failed: {e}")
            if operation_id:
                raise
            return self._get_allocation_by_name(cloud, alloc_name)

    def _ensure_public_allocation(
        self,
        cloud: CloudServices,
        inst_name: str,
        nic_name: str,
        subnet_id: str | None,
        desired_ip: str | None,
        preserved_alloc_id: str | None,
        approved_allocation_id: str | None = None,
        operation_id: str | None = None,
    ) -> tuple[str, t.Any | None]:
        alloc_name = f"{inst_name}-{nic_name}-ip"
        alloc_obj = None

        if approved_allocation_id:
            alloc_obj = self._get_allocation_by_id(cloud, approved_allocation_id)
            if self._resource_id(alloc_obj) != approved_allocation_id:
                raise RuntimeError(
                    f"VM-HA approved public allocation changed identity for {inst_name}"
                )
            approved_ip = desired_ip or self._resolve_known_allocation_ip(cloud, alloc_obj)
            if not subnet_id or not approved_ip:
                raise RuntimeError(
                    f"VM-HA approved public allocation is incomplete for {inst_name}"
                )
            alloc_obj = self._validate_vm_ha_public_allocation(
                cloud,
                alloc_obj,
                alloc_name=alloc_name,
                subnet_id=subnet_id,
                desired_ip=approved_ip,
                require_name=False,
            )
        elif desired_ip and self._vm_ha_journal is not None:
            # The explicit address is the selection; an operator-reserved name
            # need not equal our generated create name. Fail closed on lookup
            # uncertainty, then bind the exact ID through the owning effect.
            if cloud is None or not subnet_id:
                raise RuntimeError("VM-HA selected public allocation requires its SDK and subnet")
            alloc_obj = self._list_allocations_by_ip(cloud, fail_closed=True).get(desired_ip)
            if alloc_obj is not None:
                alloc_obj = self._validate_vm_ha_public_allocation(
                    cloud,
                    alloc_obj,
                    alloc_name=alloc_name,
                    subnet_id=subnet_id,
                    desired_ip=desired_ip,
                    require_name=False,
                )
        elif desired_ip and self._vm_ha_journal is None:
            alloc_obj, _ = self._find_requested_public_allocation(
                cloud,
                alloc_name,
                desired_ip,
            )
            if alloc_obj is not None:
                print(f"[VMManager] Found existing allocation with IP {desired_ip}")
                alloc_obj = self._require_public_allocation_in_gateway_subnet(
                    cloud,
                    alloc_obj,
                    subnet_id,
                    desired_ip,
                )

        if (
            alloc_obj is None
            and not desired_ip
            and preserved_alloc_id
            and self._vm_ha_journal is None
        ):
            try:
                alloc_obj = self._get_allocation_by_id(cloud, preserved_alloc_id)
                if alloc_obj:
                    preserved_ip = self.get_allocation_ip(preserved_alloc_id)
                    print(
                        f"[VMManager] Reusing preserved allocation {preserved_alloc_id} ({preserved_ip}) for {inst_name} {nic_name}"
                    )
                    alloc_obj = self._require_public_allocation_in_gateway_subnet(
                        cloud,
                        alloc_obj,
                        subnet_id,
                        preserved_ip,
                    )
            except Exception as e:
                print(
                    f"[VMManager] Could not retrieve preserved allocation {preserved_alloc_id}: {e}"
                )
                alloc_obj = None

        if alloc_obj is None and self._vm_ha_journal is None:
            alloc_obj = self._get_allocation_by_name(cloud, alloc_name)
            if alloc_obj:
                print(f"[VMManager] Found existing allocation by name: {alloc_name}")
                by_name_ip = self._resolve_known_allocation_ip(cloud, alloc_obj)
                alloc_obj = self._require_public_allocation_in_gateway_subnet(
                    cloud,
                    alloc_obj,
                    subnet_id,
                    by_name_ip,
                )

        if alloc_obj is not None:
            return alloc_name, alloc_obj

        if not subnet_id:
            raise RuntimeError(
                "[VMManager] Cannot create public IP allocation: subnet_id is not set. "
                "Resolve subnet creation first or provide a valid network_id."
            )

        if desired_ip:
            print(
                f"[VMManager] Creating public IP allocation {alloc_name} for {nic_name} in the gateway subnet requesting IP {desired_ip} ..."
            )
        else:
            print(
                f"[VMManager] Creating public IP allocation {alloc_name} for {nic_name} in the gateway subnet ..."
            )

        if cloud is None:
            return alloc_name, None
        try:
            created_alloc = self._create_public_allocation_via_client(
                cloud,
                alloc_name,
                subnet_id,
                desired_ip,
                operation_id,
            )
            if desired_ip and created_alloc is not None:
                created_alloc = self._validate_requested_public_allocation(
                    cloud,
                    created_alloc,
                    desired_ip=desired_ip,
                    alloc_name=alloc_name,
                    require_resolved_ip=False,
                )
            return alloc_name, created_alloc
        except OperationIdentityError:
            raise
        except Exception as e:
            if self._vm_ha_journal is not None:
                if (
                    not operation_id
                    or not desired_ip
                    or failure_kind(e) is not FailureKind.ALREADY_EXISTS
                ):
                    raise
                existing = self._find_ha_allocation_by_name(cloud, alloc_name)
                if existing is None:
                    raise RuntimeError(
                        f"VM-HA public allocation {alloc_name} was absent after create conflict"
                    ) from e
                return alloc_name, self._validate_vm_ha_public_allocation(
                    cloud,
                    existing,
                    alloc_name=alloc_name,
                    subnet_id=subnet_id,
                    desired_ip=desired_ip,
                )
            print(f"[VMManager] allocation create failed: {e}")

        return alloc_name, None

    def _create_private_allocation_via_client(
        self,
        cloud: CloudServices,
        alloc_name: str,
        subnet_id: str,
        operation_id: str | None = None,
    ) -> t.Any | None:
        try:
            request = create_allocation_request(
                self.project_id or "", alloc_name, subnet_id, public=False
            )
            options = (
                vm_ha_request_kwargs(operation_id)
                if operation_id
                else self._idempotency_kwargs(operation_id)
            )
            operation = cloud.operations.submit(request, **options)
            if operation_id:
                self._sync_vm_ha_operation(operation)
            else:
                self._sync_operation(operation)
            # SDK operations carry no result resource; reread the exact name.
            return self._get_allocation_by_name(cloud, alloc_name)
        except OperationIdentityError:
            raise
        except Exception as e:
            print(f"[VMManager] private allocation create via client failed: {e}")
            if operation_id:
                raise
            return self._get_allocation_by_name(cloud, alloc_name)

    def _find_ha_allocation_by_name(
        self, cloud: CloudServices | None, alloc_name: str
    ) -> ObservedAllocation | None:
        """Read one exact named HA allocation without translating failure to absence."""
        if cloud is None or not self.project_id:
            raise RuntimeError("VM-HA allocation lookup requires an SDK client and project ID")
        try:
            listed = cloud.vpc.get_allocation_by_name(
                project_id=self.project_id,
                name=alloc_name,
                policy=VM_HA_EXACT_READ,
            )
        except NebiusIdentityError:
            raise RuntimeError(
                f"VM-HA allocation {alloc_name!r} returned an inexact identity"
            ) from None
        except Exception as error:
            raise RuntimeError(
                f"VM-HA allocation {alloc_name!r} could not be classified"
            ) from error
        if listed is None:
            return None
        allocation_id = listed.id
        try:
            allocation = self.get_ha_allocation(allocation_id)
        except NebiusIdentityError:
            raise RuntimeError(
                f"VM-HA allocation {alloc_name} changed identity during re-read"
            ) from None
        if (
            allocation.id != allocation_id
            or allocation.name != alloc_name
            or allocation.parent_id != self.project_id
        ):
            raise RuntimeError(f"VM-HA allocation {alloc_name} changed identity during re-read")
        return allocation

    def _read_vm_ha_created_allocation(
        self,
        client: CloudServices,
        *,
        name: str,
        subnet_id: str | None,
        public: bool = False,
        desired_ip: str | None = None,
    ) -> str:
        allocation = self._find_ha_allocation_by_name(client, name)
        if allocation is None:
            raise RuntimeError("VM-HA allocation operation history needs a visible allocation")
        expected_family = "ipv4_public" if public else "ipv4_private"
        try:
            address = ipaddress.IPv4Interface(allocation.allocated_cidr).ip
        except ValueError:
            raise RuntimeError(
                "VM-HA allocation operation history target has no allocated IPv4 address"
            ) from None
        if (
            not allocation.id
            or allocation.name != name
            or allocation.parent_id != self.project_id
            or allocation.family != expected_family
            or not subnet_id
            or allocation.requested_subnet_id != subnet_id
            or (allocation.subnet_id and allocation.subnet_id != subnet_id)
            or allocation.state != "ALLOCATED"
            or allocation.assigned
            or allocation.interface is not None
            or allocation.load_balancer_id is not None
            or address.is_unspecified
            or (desired_ip and str(address) != self._normalize_ip_value(desired_ip))
        ):
            raise RuntimeError(
                "VM-HA allocation operation history target has a foreign resource shape"
            )
        return allocation.id

    def _ensure_vm_ha_shared_allocation(
        self,
        cloud: CloudServices | None,
        spec: GatewayGroupSpec,
        subnet_id: str | None,
    ) -> str:
        """Create or reuse exactly one deterministic shared private allocation."""
        vm_ha = spec.vm_ha
        if vm_ha is None:
            raise RuntimeError("VM-HA shared allocation requested without explicit VM HA")
        if cloud is None or not subnet_id:
            raise RuntimeError("VM-HA provisioning requires allocation SDK and resolved subnet")

        allocation_name = f"{spec.name}-{vm_ha.cluster_id}-shared-private-ip"
        effect = "provision-shared-allocation"
        binding_key = "shared-allocation-id"
        approved_owner_compute = self._vm_ha_resource_binding("shared-allocation-owner-compute")
        approved_owner_nic = self._vm_ha_resource_binding("shared-allocation-owner-nic")
        approved_owner = (
            (approved_owner_compute, approved_owner_nic)
            if approved_owner_compute and approved_owner_nic
            else None
        )
        operation_id = self._begin_vm_ha_effect(
            effect,
            read_created=partial(
                self._read_vm_ha_created_allocation, name=allocation_name, subnet_id=subnet_id
            ),
        )
        approved_allocation_id = self._vm_ha_creation_identity(effect, binding_key)
        allocation = None
        if approved_allocation_id:
            allocation = self.get_ha_allocation(approved_allocation_id)
            validate_vm_ha_shared_allocation(
                allocation,
                expected_allocation_id=approved_allocation_id,
                expected_name=allocation_name,
                expected_project_id=self.project_id or "",
                expected_subnet_id=subnet_id,
                expected_owner=approved_owner,
            )
        else:
            try:
                request = create_allocation_request(
                    self.project_id or "", allocation_name, subnet_id, public=False
                )
                operation = cloud.operations.submit(request, **vm_ha_request_kwargs(operation_id))
                self._sync_vm_ha_operation(operation)
                approved_allocation_id = accepted_resource_id(operation)
                if not approved_allocation_id:
                    raise RuntimeError(
                        "VM-HA allocation create returned no authoritative resource identity"
                    )
            except Exception as create_error:
                if failure_kind(create_error) is not FailureKind.ALREADY_EXISTS:
                    raise RuntimeError(
                        f"VM-HA shared allocation {allocation_name} could not be created"
                    ) from create_error
            allocation = self._find_ha_allocation_by_name(cloud, allocation_name)
            if allocation is None:
                raise RuntimeError(
                    f"VM-HA shared allocation {allocation_name} was absent after create"
                )

        allocation_id = self._resource_id(allocation)
        if not allocation_id:
            raise RuntimeError(f"VM-HA shared allocation {allocation_name} has no ID")
        if approved_allocation_id and allocation_id != approved_allocation_id:
            raise RuntimeError("VM-HA shared allocation changed identity after create")
        validate_vm_ha_shared_allocation(
            allocation,
            expected_allocation_id=allocation_id,
            expected_name=allocation_name,
            expected_project_id=self.project_id or "",
            expected_subnet_id=subnet_id,
            expected_owner=approved_owner,
        )
        self._complete_vm_ha_effect(
            effect,
            resource_updates={binding_key: allocation_id},
        )
        self._vm_ha_shared_allocation_id = allocation_id
        return allocation_id

    def _ensure_private_allocation(
        self,
        cloud: CloudServices,
        inst_name: str,
        nic_name: str,
        subnet_id: str | None,
        approved_allocation_id: str | None = None,
        operation_id: str | None = None,
    ) -> tuple[str, t.Any | None]:
        alloc_name = f"{inst_name}-{nic_name}-private-ip"
        alloc_obj = (
            self._get_allocation_by_id(cloud, approved_allocation_id)
            if approved_allocation_id
            else None
        )
        if approved_allocation_id and self._resource_id(alloc_obj) != approved_allocation_id:
            raise RuntimeError(
                f"VM-HA approved primary allocation changed identity for {inst_name}"
            )
        if alloc_obj is None and self._vm_ha_journal is None:
            alloc_obj = self._get_allocation_by_name(cloud, alloc_name)
        if alloc_obj is not None:
            print(f"[VMManager] Found existing private allocation by name: {alloc_name}")
            return alloc_name, alloc_obj

        if cloud is None:
            return alloc_name, None

        if not subnet_id:
            raise RuntimeError(
                "[VMManager] Cannot create private IP allocation: subnet_id is not set. "
                "Resolve subnet creation first or provide a valid network_id."
            )

        print(
            f"[VMManager] Creating static private IP allocation {alloc_name} for {nic_name} in the gateway subnet ..."
        )
        try:
            return alloc_name, self._create_private_allocation_via_client(
                cloud,
                alloc_name,
                subnet_id,
                operation_id,
            )
        except OperationIdentityError:
            raise
        except Exception as e:
            print(f"[VMManager] private allocation create failed: {e}")
            if self._vm_ha_journal is not None:
                raise
            return alloc_name, None

    def _ensure_instance_allocations(
        self,
        cloud: CloudServices | None,
        spec: GatewayGroupSpec,
        inst_name: str,
        instance_index: int,
        provisioning: VMProvisioningConfig,
        preserved_alloc_ids: list[str],
        vm_ips: dict[str, str],
    ) -> list[str]:
        desired_ips = self._desired_public_ips(spec, instance_index, provisioning.num_nics)
        alloc_ids: list[str] = []
        self._private_alloc_ids[inst_name] = []

        if cloud is None:
            return alloc_ids

        for nic_index in range(provisioning.num_nics):
            nic_name = f"eth{nic_index}"
            desired_ip = desired_ips[nic_index] if nic_index < len(desired_ips) else None
            preserved_alloc_id = (
                preserved_alloc_ids[nic_index] if nic_index < len(preserved_alloc_ids) else None
            )
            public_effect = f"provision-{inst_name}-{nic_name}-public-allocation"
            public_key = f"public-allocation:{inst_name}:{nic_name}"
            public_operation_id = (
                self._begin_vm_ha_effect(
                    public_effect,
                    read_created=partial(
                        self._read_vm_ha_created_allocation,
                        name=f"{inst_name}-{nic_name}-ip",
                        subnet_id=provisioning.subnet_id,
                        public=True,
                        desired_ip=desired_ip,
                    ),
                )
                if spec.vm_ha is not None
                else None
            )
            alloc_name, alloc_obj = self._ensure_public_allocation(
                cloud,
                inst_name,
                nic_name,
                provisioning.subnet_id,
                desired_ip,
                preserved_alloc_id,
                approved_allocation_id=self._vm_ha_creation_identity(public_effect, public_key),
                operation_id=public_operation_id,
            )
            alloc_id = self._resource_id(alloc_obj)
            if alloc_id:
                alloc_ids.append(alloc_id)
                print(f"[VMManager] Public IP allocation {alloc_name} ready: {alloc_id}")
                if nic_index == 0:
                    alloc_ip = self.get_allocation_ip(alloc_id)
                    if alloc_ip:
                        vm_ips[inst_name] = alloc_ip
                if spec.vm_ha is not None:
                    self._complete_vm_ha_effect(
                        public_effect,
                        resource_updates={public_key: alloc_id},
                    )
            elif spec.vm_ha is not None:
                raise RuntimeError(f"VM-HA member {inst_name} requires an exact public allocation")

            private_effect = f"provision-{inst_name}-{nic_name}-primary-allocation"
            private_key = f"primary-allocation:{inst_name}:{nic_name}"
            private_operation_id = (
                self._begin_vm_ha_effect(
                    private_effect,
                    read_created=partial(
                        self._read_vm_ha_created_allocation,
                        name=f"{inst_name}-{nic_name}-private-ip",
                        subnet_id=provisioning.subnet_id,
                    ),
                )
                if spec.vm_ha is not None
                else None
            )
            private_alloc_name, private_alloc_obj = self._ensure_private_allocation(
                cloud,
                inst_name,
                nic_name,
                provisioning.subnet_id,
                approved_allocation_id=self._vm_ha_creation_identity(private_effect, private_key),
                operation_id=private_operation_id,
            )
            private_alloc_id = self._resource_id(private_alloc_obj)
            if private_alloc_id:
                self._private_alloc_ids[inst_name].append(private_alloc_id)
                print(
                    f"[VMManager] Private IP allocation {private_alloc_name} ready: {private_alloc_id}"
                )
                if spec.vm_ha is not None:
                    self._complete_vm_ha_effect(
                        private_effect,
                        resource_updates={private_key: private_alloc_id},
                    )
            elif spec.vm_ha is not None:
                raise RuntimeError(
                    f"VM-HA member {inst_name} requires an independent primary private allocation"
                )

        return alloc_ids

    def _build_instance_create_request(
        self,
        inst_name: str,
        provisioning: VMProvisioningConfig,
        boot_disk_id: str,
        alloc_ids: list[str],
        private_alloc_ids: list[str],
    ) -> t.Any:
        """Build the reviewed request without discovery, mutation or secret persistence."""
        if not boot_disk_id or not boot_disk_id.strip():
            raise RuntimeError("Compute creation requires an authoritative boot disk identity")
        require_cloud_init_size(provisioning.cloud_init)
        interfaces = []
        if provisioning.num_nics > 0:
            interfaces.append(
                compute_requests.NetworkInterfaceIntent(
                    name="eth0",
                    subnet_id=provisioning.subnet_id,
                    public_allocation_id=alloc_ids[0] if alloc_ids else None,
                    private_allocation_id=private_alloc_ids[0] if private_alloc_ids else None,
                    security_group_ids=tuple(provisioning.security_group_ids),
                )
            )
        return compute_requests.instance(
            project=self.project_id or "",
            name=inst_name,
            disk_id=boot_disk_id,
            platform=provisioning.platform,
            preset=provisioning.preset or None,
            cloud_init=provisioning.cloud_init,
            interfaces=interfaces,
        )

    def _create_instance_with_fallback(
        self,
        client: CloudServices,
        inst_name: str,
        provisioning: VMProvisioningConfig,
        boot_disk_id: str | None,
        alloc_ids: list[str],
        vm_ips: dict[str, str],
        *,
        strict_vm_ha: bool = False,
        operation_id: str | None = None,
    ) -> bool:
        if not boot_disk_id or not boot_disk_id.strip():
            raise RuntimeError("Compute creation requires an authoritative boot disk identity")
        require_cloud_init_size(provisioning.cloud_init)

        created = False
        try:
            print(
                f"[VMManager] Creating instance {inst_name} via InstanceServiceClient (project_id={self.project_id}) ..."
            )
            req = self._build_instance_create_request(
                inst_name,
                provisioning,
                boot_disk_id,
                alloc_ids,
                self._private_alloc_ids.get(inst_name, []),
            )
            try:
                op = client.operations.submit(
                    req,
                    **(
                        vm_ha_request_kwargs(operation_id)
                        if strict_vm_ha
                        else self._idempotency_kwargs(operation_id)
                    ),
                )
                if strict_vm_ha:
                    self._sync_vm_ha_operation(op)
                else:
                    self._sync_operation(op)
                created = True
                print(f"[VMManager] Instance {inst_name} created successfully via SDK")

                print(f"[VMManager] Waiting for {inst_name} to receive public IP...")
                max_ip_wait = 60
                ip_wait_interval = 5
                for attempt in range(max_ip_wait // ip_wait_interval):
                    time.sleep(ip_wait_interval)
                    vm_ip = self.get_vm_public_ip(inst_name)
                    if vm_ip:
                        print(f"[VMManager] {inst_name} ready with IP: {vm_ip}")
                        vm_ips[inst_name] = vm_ip
                        break
                    if attempt < (max_ip_wait // ip_wait_interval) - 1:
                        print(
                            f"[VMManager] Waiting for IP assignment ({(attempt + 1) * ip_wait_interval}s elapsed)..."
                        )
                else:
                    print(
                        f"[VMManager] Warning: {inst_name} did not receive public IP within {max_ip_wait}s"
                    )
            except Exception as error:
                if strict_vm_ha:
                    raise
                raise RuntimeError("Compute creation or readiness verification failed") from error
        except Exception as error:
            if strict_vm_ha:
                raise
            raise RuntimeError(
                "Compute creation failed; inspect the existing target before retrying"
            ) from error

        return created

    def _provision_instance(
        self,
        client: CloudServices,
        cloud: CloudServices | None,
        spec: GatewayGroupSpec,
        instance_index: int,
        recreate: bool,
        provisioning: VMProvisioningConfig | None,
        preserved_allocations: dict[str, list[str]],
        vm_ips: dict[str, str],
        expected_vm_exists: bool | None = None,
    ) -> None:
        inst_name = f"{spec.name}-{instance_index}"
        vm_exists = self._instance_exists(client, inst_name)
        compute_key = f"compute:{inst_name}"
        compute_effect = f"provision-{inst_name}-compute"
        approved_compute_id = self._vm_ha_resource_binding(compute_key)
        transaction = self._vm_ha_journal.state.transaction if self._vm_ha_journal else None
        pending_compute = transaction is not None and transaction.pending_effect == compute_effect
        resume_accepted = (
            transaction is not None
            and pending_compute
            and transaction.accepted_cloud_operation_id is not None
        )
        if expected_vm_exists is not None and vm_exists != expected_vm_exists:
            raise RuntimeError(
                f"VM-HA member {inst_name} changed existence after identity preflight"
            )
        if vm_exists and not recreate:
            if spec.vm_ha is not None:
                authoritative = self._get_ha_instance_by_name(client, inst_name)
                observed_compute_id = self._resource_id(authoritative)
                if approved_compute_id and not pending_compute:
                    if observed_compute_id != approved_compute_id:
                        raise RuntimeError(f"VM-HA Compute identity changed for {inst_name}")
                elif not pending_compute:
                    raise RuntimeError(
                        f"VM-HA Compute {inst_name} exists without approved transaction identity"
                    )
                else:
                    # Settle the journaled operation below. A name alone is
                    # never authority to adopt an existing instance.
                    vm_exists = False
            if vm_exists:
                print(
                    f"[VMManager] VM {inst_name} already exists (recreate=False), skipping creation"
                )
                vm_ip = self.get_vm_public_ip(inst_name)
                if vm_ip:
                    vm_ips[inst_name] = vm_ip
                    print(f"[VMManager] {inst_name} IP: {vm_ip}")
                return
        if vm_exists and recreate:
            raise RuntimeError("Compute remains present after requested deletion")

        if provisioning is None:
            raise RuntimeError(
                f"[VMManager] Internal error: provisioning config missing for {inst_name}."
            )

        if resume_accepted:
            # The accepted create can already own its disk and addresses. Do
            # not replay detached-allocation admission or submit another create.
            # The postcondition below proves the original dependency bindings.
            self._begin_vm_ha_effect(compute_effect)
            if not self._vm_ha_accepted_resource_ids.get(compute_effect):
                raise RuntimeError("VM-HA accepted Compute operation could not be proven")
        else:
            boot_disk_id = self._ensure_boot_disk(
                client,
                spec,
                inst_name,
                provisioning,
                recreate,
            )
            alloc_ids = self._ensure_instance_allocations(
                cloud,
                spec,
                inst_name,
                instance_index,
                provisioning,
                preserved_allocations.get(inst_name, []),
                vm_ips,
            )
            operation_id = (
                self._begin_vm_ha_effect(compute_effect) if spec.vm_ha is not None else None
            )
            if not self._create_instance_with_fallback(
                client,
                inst_name,
                provisioning,
                boot_disk_id,
                alloc_ids,
                vm_ips,
                strict_vm_ha=spec.vm_ha is not None,
                operation_id=operation_id,
            ):
                raise RuntimeError("Compute creation did not complete")
        from .security_groups import capture

        created_instance = self._get_vm_by_name(client, inst_name)
        if created_instance is None:
            raise RuntimeError(
                "Created gateway identity is unavailable for Security Group verification"
            )
        if (
            resume_accepted
            and self._resource_id(created_instance)
            != self._vm_ha_accepted_resource_ids[compute_effect]
        ):
            raise RuntimeError("VM-HA accepted Compute differs from the security group target")
        groups = capture(client, created_instance)
        if len(groups) != provisioning.num_nics or any(
            group.subnet_id != provisioning.subnet_id
            or group.explicit_ids != tuple(sorted(provisioning.security_group_ids))
            for group in groups
        ):
            raise RuntimeError(
                "Created gateway Security Groups differ from the desired customer policy"
            )
        if spec.vm_ha is not None:
            authoritative = self._get_ha_instance_by_name(client, inst_name)
            compute_id = self._resource_id(authoritative)
            if not compute_id:
                raise RuntimeError(f"VM-HA Compute {inst_name} has no identity")
            expected_compute_id = self._vm_ha_creation_identity(compute_effect, compute_key)
            if expected_compute_id and expected_compute_id != compute_id:
                raise RuntimeError(f"VM-HA Compute identity changed for {inst_name}")
            self._complete_vm_ha_effect(
                compute_effect,
                resource_updates={compute_key: compute_id},
            )
            if resume_accepted:
                vm_ip = self.get_vm_public_ip(inst_name)
                if vm_ip:
                    vm_ips[inst_name] = vm_ip

    def _log_scaffold_mode_instances(self, spec: GatewayGroupSpec) -> None:
        for i in range(spec.instance_count):
            inst_name = f"{spec.name}-{i}"
            inst_ips = spec.external_ips[i] if i < len(spec.external_ips) else []
            pub_ip = inst_ips[0] if inst_ips else None
            print(
                f"[VMManager] ensure instance {inst_name} pub_ip={pub_ip} platform={spec.vm_spec.get('platform')} subnet={self._gateway_subnet_name(spec)}"
            )

    def validate_missing_vm_ha_standby_replacement(
        self,
        spec: GatewayGroupSpec,
        local_prefixes: list[str] | None,
        *,
        target_instance_name: str,
        retired_compute_id: str,
        replacement_disk_name: str,
        primary_allocation_id: str,
        public_allocation_id: str,
    ) -> None:
        """Prove the creation-only replacement footprint without touching old disks."""

        if spec.vm_ha is None:
            raise RuntimeError("VM-HA missing standby replacement requires explicit HA intent")
        client = self._get_client()
        if client is None:
            raise RuntimeError("VM-HA missing standby replacement requires the Nebius SDK")
        self._require_ha_compute_absent(retired_compute_id)
        if self._get_vm_by_name_for_vm_ha_preflight(client, target_instance_name) is not None:
            raise RuntimeError("VM-HA missing standby configured Compute name is occupied")
        if self._get_ha_disk_by_name(client, replacement_disk_name) is not None:
            raise RuntimeError("VM-HA fresh standby disk name is already occupied")
        cloud = self._optional_cloud(client)
        if cloud is None:
            raise RuntimeError("VM-HA missing standby replacement requires the Allocation API")
        self._require_retained_allocation(
            cloud,
            primary_allocation_id,
            require_detached=True,
        )
        self._require_retained_allocation(
            cloud,
            public_allocation_id,
            require_detached=True,
        )
        self._vm_ha_effect_spec = spec
        self._vm_ha_effect_prefixes = local_prefixes

    def replace_missing_vm_ha_standby(
        self,
        spec: GatewayGroupSpec,
        local_prefixes: list[str] | None,
        *,
        approval_digest: str,
    ) -> VMProvisioningResult:
        """Create a fresh disk and Compute for one lifecycle-proven missing non-owner."""

        journal = self._vm_ha_journal
        if spec.vm_ha is None or journal is None or journal.state.transaction is None:
            raise RuntimeError("VM-HA missing standby replacement requires durable HA intent")
        state = journal.state
        transaction = t.cast(VMHAMigrationTransaction, state.transaction)
        if (
            state.status not in {VMHALifecycleStatus.PROVISIONING, VMHALifecycleStatus.ACTIVATING}
            or transaction.approval_kind != "recovery"
        ):
            raise RuntimeError(
                "VM-HA missing standby replacement requires its active transaction checkpoint"
            )
        bindings = dict(transaction.resource_bindings)
        matches: list[tuple[VMHALifecycleMember, int]] = []
        for member in state.members:
            cycle = vm_ha_passive_replacement_cycle_for_approval(
                bindings,
                member.instance_name,
                approval_digest,
            )
            if (
                cycle is not None
                and vm_ha_missing_standby_disk_name_binding_key(
                    member.instance_name,
                    cycle,
                )
                in bindings
            ):
                matches.append((member, cycle))
        if len(matches) != 1:
            raise RuntimeError("VM-HA missing standby replacement approval is not exact")
        target, replacement_cycle = matches[0]
        target_name = target.instance_name
        retired_compute_id = bindings.get(
            vm_ha_passive_replacement_binding_key(
                "retired-compute",
                target_name,
                replacement_cycle,
            )
        )
        retired_disk_id = bindings.get(
            vm_ha_passive_replacement_binding_key(
                "retired-disk",
                target_name,
                replacement_cycle,
            )
        )
        replacement_disk_name = bindings.get(
            vm_ha_missing_standby_disk_name_binding_key(
                target_name,
                replacement_cycle,
            )
        )
        primary_id = vm_ha_effective_resource_bindings(bindings).get(
            f"primary-allocation:{target_name}:eth0"
        )
        public_id = vm_ha_effective_resource_bindings(bindings).get(
            f"public-allocation:{target_name}:eth0"
        )
        if not all(
            (
                retired_compute_id,
                retired_disk_id,
                replacement_disk_name,
                primary_id,
                public_id,
            )
        ):
            raise RuntimeError("VM-HA missing standby replacement bindings are incomplete")

        client = self._get_client()
        if client is None:
            raise RuntimeError("VM-HA missing standby replacement requires the Nebius SDK")
        self._vm_ha_effect_spec = spec
        self._vm_ha_effect_prefixes = local_prefixes

        def replacement_result() -> VMProvisioningResult:
            try:
                route_targets = tuple(
                    sorted(
                        (
                            VMHARouteTarget.model_validate(json.loads(value))
                            for value in state.route_targets
                        ),
                        key=lambda target: (
                            target.project_id,
                            target.network_id,
                            target.workload_subnet_id,
                            target.route_table_id,
                        ),
                    )
                )
            except (TypeError, ValueError, json.JSONDecodeError) as error:
                raise RuntimeError("VM-HA lifecycle route targets are malformed") from error
            self._vm_ha_shared_allocation_id = state.allocation_id
            self._vm_ha_route_targets = route_targets
            vm_ips: dict[str, str] = {}
            for member in state.members:
                instance = self._get_ha_instance_by_name(client, member.instance_name)
                public_ip = self._vm_public_ip_from_object(instance)
                if not public_ip:
                    raise RuntimeError(
                        f"VM-HA member {member.instance_name} has no authoritative public IP"
                    )
                vm_ips[member.instance_name] = public_ip
            return VMProvisioningResult(
                vm_ips,
                vm_ha_runtime_binding=self._build_vm_ha_runtime_binding(client, spec),
            )

        completed = set(transaction.completed_effects)
        create_disk_effect = vm_ha_missing_standby_replacement_effect(
            target_name,
            replacement_cycle,
            "create-boot-disk",
        )
        create_compute_effect = vm_ha_missing_standby_replacement_effect(
            target_name,
            replacement_cycle,
            "create-compute",
        )

        if create_compute_effect in completed:
            replacement_compute_id = self._vm_ha_resource_binding(f"compute:{target_name}")
            replacement_compute = self._get_ha_instance_by_name(client, target_name)
            if (
                not replacement_compute_id
                or replacement_compute_id == retired_compute_id
                or self._resource_id(replacement_compute) != replacement_compute_id
            ):
                raise RuntimeError("VM-HA completed missing standby identity drifted")
            from .security_groups import verify_desired

            verify_desired(client, replacement_compute, spec.security_group_ids)
            replacement_public_ip = self._vm_public_ip_from_object(replacement_compute)
            if not replacement_public_ip:
                raise RuntimeError("VM-HA completed missing standby has no public IP")
            self._wait_for_vm_ha_member_ssh(
                target_name,
                replacement_public_ip,
                username=(
                    spec.vm_spec.get("ssh_username") or os.environ.get("VPNGW_SSH_USER", "ubuntu")
                ),
            )
            return replacement_result()

        self._verify_vm_ha_transaction_preconditions(spec, local_prefixes)
        self._require_ha_compute_absent(t.cast(str, retired_compute_id))
        current_target = self._get_vm_by_name_for_vm_ha_preflight(client, target_name)
        pending_compute = transaction.pending_effect == create_compute_effect
        accepted_compute = bool(
            pending_compute
            and transaction.accepted_cloud_operation_effect == create_compute_effect
            and transaction.accepted_cloud_operation_id
        )
        if current_target is not None and not accepted_compute:
            raise RuntimeError("VM-HA missing standby Compute name is occupied")

        resumed_compute_operation_id: str | None = None
        expected_allocation_owner: AllocationOwner | None = None
        if accepted_compute:
            resumed_compute_operation_id = self._begin_vm_ha_effect(create_compute_effect)
            accepted_compute_id = self._vm_ha_accepted_resource_ids.get(create_compute_effect)
            if (
                current_target is None
                or not accepted_compute_id
                or self._resource_id(current_target) != accepted_compute_id
                or not target.network_interface_name
            ):
                raise RuntimeError("VM-HA accepted missing standby Compute identity is invalid")
            expected_allocation_owner = AllocationOwner(
                accepted_compute_id,
                target.network_interface_name,
            )

        expected_names = {member.instance_name for member in state.members}
        rendered = self._prepare_gateway_ssh_enrollment_cloud_inits(
            spec,
            local_prefixes,
            expected_names - {target_name},
            False,
        )
        target_cloud_init = rendered.get(target_name)
        if not target_cloud_init:
            raise RuntimeError("VM-HA missing standby cloud-init was not prevalidated")
        provisioning = replace(
            self._build_vm_provisioning_config(client, spec, local_prefixes),
            cloud_init=target_cloud_init,
        )
        cloud = self._optional_cloud(client)
        if cloud is None:
            raise RuntimeError("VM-HA missing standby replacement requires the Allocation API")
        self._require_retained_allocation(
            cloud,
            t.cast(str, primary_id),
            require_detached=expected_allocation_owner is None,
            expected_owner=expected_allocation_owner,
        )
        self._require_retained_allocation(
            cloud,
            t.cast(str, public_id),
            require_detached=expected_allocation_owner is None,
            expected_owner=expected_allocation_owner,
        )

        replacement_disk_key = vm_ha_passive_replacement_binding_key(
            "disk",
            target_name,
            replacement_cycle,
        )
        replacement_disk_id = bindings.get(replacement_disk_key)
        if create_disk_effect not in completed:
            operation_id, disk_request = self._begin_vm_ha_boot_disk(
                client, spec, provisioning, t.cast(str, replacement_disk_name), create_disk_effect
            )
            transaction = t.cast(VMHAMigrationTransaction, journal.state.transaction)
            accepted_disk = bool(
                transaction.accepted_cloud_operation_effect == create_disk_effect
                and transaction.accepted_cloud_operation_id
            )
            replacement_disk = self._get_ha_disk_by_name(
                client,
                t.cast(str, replacement_disk_name),
            )
            if replacement_disk is not None and not accepted_disk:
                raise RuntimeError("VM-HA fresh standby disk name is occupied")
            if not accepted_disk:
                if disk_request is None or not operation_id:
                    raise RuntimeError("VM-HA standby boot disk request is unavailable")
                replacement_disk_id = self._submit_boot_disk_create(
                    client, disk_request, t.cast(str, replacement_disk_name), operation_id
                )
                replacement_disk = self._get_ha_disk_by_name(
                    client,
                    t.cast(str, replacement_disk_name),
                )
            else:
                replacement_disk_id = self._resource_id(replacement_disk)
            accepted_disk_id = self._vm_ha_accepted_resource_ids.get(create_disk_effect)
            if (
                not replacement_disk_id
                or replacement_disk is None
                or self._resource_id(replacement_disk) != replacement_disk_id
                or replacement_disk_id == retired_disk_id
                or accepted_disk_id != replacement_disk_id
            ):
                raise RuntimeError("VM-HA fresh standby disk identity is invalid")
            self._complete_vm_ha_effect(
                create_disk_effect,
                resource_updates={replacement_disk_key: replacement_disk_id},
            )
            completed.add(create_disk_effect)
        else:
            replacement_disk = self._get_ha_disk_by_name(
                client,
                t.cast(str, replacement_disk_name),
            )
            if (
                not replacement_disk_id
                or replacement_disk is None
                or self._resource_id(replacement_disk) != replacement_disk_id
                or replacement_disk_id == retired_disk_id
            ):
                raise RuntimeError("VM-HA completed fresh standby disk identity drifted")

        operation_id = resumed_compute_operation_id or self._begin_vm_ha_effect(
            create_compute_effect
        )
        transaction = t.cast(VMHAMigrationTransaction, journal.state.transaction)
        accepted_compute = bool(
            transaction.accepted_cloud_operation_effect == create_compute_effect
            and transaction.accepted_cloud_operation_id
        )
        occupant = self._get_vm_by_name_for_vm_ha_preflight(client, target_name)
        if occupant is not None and not accepted_compute:
            raise RuntimeError("VM-HA missing standby Compute name is occupied")
        vm_ips: dict[str, str] = {}
        self._private_alloc_ids[target_name] = [t.cast(str, primary_id)]
        if not accepted_compute:
            created = self._create_instance_with_fallback(
                client,
                target_name,
                provisioning,
                replacement_disk_id,
                [t.cast(str, public_id)],
                vm_ips,
                strict_vm_ha=True,
                operation_id=operation_id,
            )
            if not created:
                raise RuntimeError("VM-HA missing standby Compute was not created")
            occupant = self._get_ha_instance_by_name(client, target_name)
        replacement_compute_id = self._resource_id(occupant)
        accepted_compute_id = self._vm_ha_accepted_resource_ids.get(create_compute_effect)
        if (
            occupant is None
            or not replacement_compute_id
            or replacement_compute_id == retired_compute_id
            or accepted_compute_id != replacement_compute_id
        ):
            raise RuntimeError("VM-HA fresh standby Compute identity is invalid")
        replacement_compute = occupant
        from .security_groups import verify_desired

        verify_desired(client, replacement_compute, spec.security_group_ids)
        self._complete_vm_ha_effect(
            create_compute_effect,
            resource_updates={
                vm_ha_passive_replacement_binding_key(
                    "compute",
                    target_name,
                    replacement_cycle,
                ): replacement_compute_id,
            },
        )
        replacement_public_ip = self._vm_public_ip_from_object(replacement_compute)
        if not replacement_public_ip:
            replacement_public_ip = vm_ips.get(target_name)
        if not replacement_public_ip:
            raise RuntimeError("VM-HA fresh standby has no public IP")
        self._wait_for_vm_ha_member_ssh(
            target_name,
            replacement_public_ip,
            username=(
                spec.vm_spec.get("ssh_username") or os.environ.get("VPNGW_SSH_USER", "ubuntu")
            ),
        )
        return replacement_result()

    def replace_failed_vm_ha_passive(
        self,
        spec: GatewayGroupSpec,
        local_prefixes: list[str] | None,
        *,
        approval_digest: str,
    ) -> None:
        """Replace only a transaction-created passive that failed initial bootstrap."""

        journal = self._vm_ha_journal
        if spec.vm_ha is None or journal is None or journal.state.transaction is None:
            raise RuntimeError("VM-HA passive replacement requires durable explicit HA intent")
        state = journal.state
        if state.status is not VMHALifecycleStatus.PROVISIONING:
            raise RuntimeError("VM-HA passive replacement requires a PROVISIONING checkpoint")
        transaction = state.transaction
        assert transaction is not None
        passive_member = next(
            (member for member in state.members if member.role == "passive"),
            None,
        )
        if passive_member is None:
            raise RuntimeError("VM-HA passive replacement has no configured passive")
        passive_name = passive_member.instance_name
        bindings = dict(transaction.resource_bindings)
        replacement_cycle = vm_ha_passive_replacement_cycle_for_approval(
            bindings,
            passive_name,
            approval_digest,
        )
        if replacement_cycle is None:
            cycles = vm_ha_passive_replacement_cycles(bindings, passive_name)
            replacement_cycle = (cycles[-1] + 1) if cycles else 1
            current_bindings = vm_ha_effective_resource_bindings(bindings)
            retired_compute_id = current_bindings.get(f"compute:{passive_name}")
            retired_disk_id = current_bindings.get(f"disk:{passive_name}")
        else:
            retired_compute_id = bindings.get(
                vm_ha_passive_replacement_binding_key(
                    "retired-compute",
                    passive_name,
                    replacement_cycle,
                )
            )
            retired_disk_id = bindings.get(
                vm_ha_passive_replacement_binding_key(
                    "retired-disk",
                    passive_name,
                    replacement_cycle,
                )
            )
        if not retired_compute_id or not retired_disk_id:
            raise RuntimeError("VM-HA passive replacement lacks exact retired identities")

        client = self._get_client()
        if client is None:
            raise RuntimeError("VM-HA passive replacement requires the Nebius SDK")
        self._vm_ha_effect_spec = spec
        self._vm_ha_effect_prefixes = local_prefixes
        before = self._stable_vm_ha_effect_observation()
        journal.authorize_failed_passive_replacement(
            passive_instance_name=passive_name,
            approval_digest=approval_digest,
            retired_compute_id=retired_compute_id,
            retired_disk_id=retired_disk_id,
            current_observation=before,
            replacement_cycle=replacement_cycle,
        )
        self._verify_vm_ha_transaction_preconditions(spec, local_prefixes)
        transaction = journal.state.transaction
        assert transaction is not None
        completed = set(transaction.completed_effects)

        create_compute_effect = vm_ha_passive_replacement_effect(
            passive_name,
            replacement_cycle,
            "create-compute",
        )
        if create_compute_effect in completed:
            replacement_compute_id = self._vm_ha_resource_binding(f"compute:{passive_name}")
            replacement_compute = self._get_ha_instance_by_name(client, passive_name)
            if (
                not replacement_compute_id
                or replacement_compute_id == retired_compute_id
                or self._resource_id(replacement_compute) != replacement_compute_id
            ):
                raise RuntimeError("VM-HA completed passive replacement identity drifted")
            from .security_groups import verify_desired

            verify_desired(client, replacement_compute, spec.security_group_ids)
            replacement_public_ip = self._vm_public_ip_from_object(replacement_compute)
            if not replacement_public_ip:
                raise RuntimeError("VM-HA completed passive replacement has no public IP")
            self._wait_for_vm_ha_member_ssh(
                passive_name,
                replacement_public_ip,
                username=(
                    spec.vm_spec.get("ssh_username") or os.environ.get("VPNGW_SSH_USER", "ubuntu")
                ),
            )
            return

        current_members = self._discover_vm_ha_members(client, spec)
        expected_names = {member.instance_name for member in state.members}
        active_names = {member.instance_name for member in state.members if member.role == "active"}
        if frozenset(current_members) not in {
            frozenset(expected_names),
            frozenset(active_names),
        }:
            raise RuntimeError("VM-HA passive replacement member set changed before deletion")
        rendered = self._prepare_gateway_ssh_enrollment_cloud_inits(
            spec,
            local_prefixes,
            expected_names - {passive_name},
            False,
        )
        passive_cloud_init = rendered.get(passive_name)
        if not passive_cloud_init:
            raise RuntimeError("VM-HA passive replacement cloud-init was not prevalidated")
        provisioning = replace(
            self._build_vm_provisioning_config(client, spec, local_prefixes),
            cloud_init=passive_cloud_init,
        )
        cloud = self._optional_cloud(client)
        if cloud is None:
            raise RuntimeError("VM-HA passive replacement requires the Allocation API")
        primary_id = self._vm_ha_resource_binding(f"primary-allocation:{passive_name}:eth0")
        public_id = self._vm_ha_resource_binding(f"public-allocation:{passive_name}:eth0")
        if not primary_id or not public_id:
            raise RuntimeError("VM-HA passive replacement lacks retained member allocations")
        self._require_retained_allocation(
            cloud,
            primary_id,
            require_detached=False,
        )
        self._require_retained_allocation(
            cloud,
            public_id,
            require_detached=False,
        )

        delete_compute_effect = vm_ha_passive_replacement_effect(
            passive_name,
            replacement_cycle,
            "delete-compute",
        )
        if delete_compute_effect not in completed:
            operation_id = self._begin_vm_ha_effect(
                delete_compute_effect, target_id=retired_compute_id
            )
            current_passive = self._get_vm_by_name_for_vm_ha_preflight(client, passive_name)
            if current_passive is not None:
                if self._resource_id(current_passive) != retired_compute_id:
                    raise RuntimeError("VM-HA passive replacement Compute identity changed")
                if self._vm_ha_effect_has_accepted_operation(delete_compute_effect):
                    raise RuntimeError("VM-HA retired passive Compute still exists after deletion")

                operation = client.operations.submit(
                    compute_requests.delete_instance(retired_compute_id),
                    **vm_ha_request_kwargs(operation_id),
                )
                self._sync_vm_ha_operation(operation, target_id=retired_compute_id)
            if self._get_vm_by_name_for_vm_ha_preflight(client, passive_name) is not None:
                raise RuntimeError("VM-HA retired passive Compute still exists after deletion")
            self._require_ha_compute_absent(retired_compute_id)
            self._complete_vm_ha_effect(delete_compute_effect)
            completed.add(delete_compute_effect)

        accepted_compute = self._vm_ha_effect_has_accepted_operation(create_compute_effect)
        resumed_operation_id = None
        expected_owner = None
        if accepted_compute:
            resumed_operation_id = self._begin_vm_ha_effect(create_compute_effect)
            identifier = self._vm_ha_accepted_resource_ids.get(create_compute_effect)
            current = self._get_vm_by_name_for_vm_ha_preflight(client, passive_name)
            if (
                not identifier
                or identifier == retired_compute_id
                or current is None
                or self._resource_id(current) != identifier
                or not passive_member.network_interface_name
            ):
                raise RuntimeError("VM-HA accepted passive replacement identity is invalid")
            expected_owner = AllocationOwner(identifier, passive_member.network_interface_name)
        for allocation_id in (primary_id, public_id):
            self._require_retained_allocation(
                cloud,
                allocation_id,
                require_detached=expected_owner is None,
                expected_owner=expected_owner,
            )

        boot_disk_name = f"{passive_name}-boot"
        delete_disk_effect = vm_ha_passive_replacement_effect(
            passive_name,
            replacement_cycle,
            "delete-boot-disk",
        )
        if delete_disk_effect not in completed:
            operation_id = self._begin_vm_ha_effect(delete_disk_effect, target_id=retired_disk_id)
            disk = self._get_ha_disk_by_name(client, boot_disk_name)
            if disk is not None:
                if (
                    self._resource_id(disk) != retired_disk_id
                    or disk.name != boot_disk_name
                    or disk.parent_id != (self.project_id or "")
                ):
                    raise RuntimeError("VM-HA passive replacement boot disk identity changed")
                if self._vm_ha_effect_has_accepted_operation(delete_disk_effect):
                    raise RuntimeError(
                        "VM-HA retired passive boot disk still exists after deletion"
                    )

                operation = client.operations.submit(
                    compute_requests.delete_disk(retired_disk_id),
                    **vm_ha_request_kwargs(operation_id),
                )
                self._sync_vm_ha_operation(operation, target_id=retired_disk_id)
            if self._get_ha_disk_by_name(client, boot_disk_name) is not None:
                raise RuntimeError("VM-HA retired passive boot disk still exists after deletion")
            if self._get_disk_by_id(client, retired_disk_id) is not None:
                raise RuntimeError("VM-HA retired passive boot disk still exists after deletion")
            self._complete_vm_ha_effect(delete_disk_effect)
            completed.add(delete_disk_effect)

        create_disk_effect = vm_ha_passive_replacement_effect(
            passive_name,
            replacement_cycle,
            "create-boot-disk",
        )
        disk_request = None
        operation_id = None
        if create_disk_effect not in completed:
            operation_id, disk_request = self._begin_vm_ha_boot_disk(
                client, spec, provisioning, boot_disk_name, create_disk_effect
            )
        replacement_disk = self._get_ha_disk_by_name(client, boot_disk_name)
        replacement_disk_id = self._resource_id(replacement_disk)
        if create_disk_effect in completed:
            if not replacement_disk_id or (
                self._vm_ha_resource_binding(f"disk:{passive_name}") != replacement_disk_id
            ):
                raise RuntimeError("VM-HA replacement passive boot disk identity drifted")
        elif not self._vm_ha_effect_has_accepted_operation(create_disk_effect):
            if replacement_disk is not None:
                raise RuntimeError("VM-HA replacement passive boot disk name is occupied")
            if not operation_id:
                raise RuntimeError("VM-HA replacement passive disk lacks operation identity")
            if disk_request is None:
                raise RuntimeError("VM-HA replacement boot disk request is unavailable")
            replacement_disk_id = self._submit_boot_disk_create(
                client, disk_request, boot_disk_name, operation_id
            )
            replacement_disk = self._get_ha_disk_by_name(client, boot_disk_name)
        if (
            not replacement_disk_id
            or replacement_disk is None
            or self._resource_id(replacement_disk) != replacement_disk_id
            or replacement_disk_id == retired_disk_id
        ):
            raise RuntimeError("VM-HA replacement passive boot disk identity is invalid")
        if create_disk_effect not in completed:
            if self._vm_ha_accepted_resource_ids.get(create_disk_effect) != replacement_disk_id:
                raise RuntimeError("VM-HA accepted passive disk identity is invalid")
            self._complete_vm_ha_effect(
                create_disk_effect,
                resource_updates={
                    vm_ha_passive_replacement_binding_key(
                        "disk",
                        passive_name,
                        replacement_cycle,
                    ): replacement_disk_id
                },
            )

        operation_id = (
            resumed_operation_id
            if accepted_compute
            else self._begin_vm_ha_effect(create_compute_effect)
        )
        occupant = self._get_vm_by_name_for_vm_ha_preflight(client, passive_name)
        vm_ips: dict[str, str] = {}
        self._private_alloc_ids[passive_name] = [primary_id]
        if not accepted_compute:
            if occupant is not None:
                raise RuntimeError("VM-HA replacement passive Compute name is occupied")
            if not operation_id:
                raise RuntimeError("VM-HA replacement passive Compute lacks operation identity")
            created = self._create_instance_with_fallback(
                client,
                passive_name,
                provisioning,
                replacement_disk_id,
                [public_id],
                vm_ips,
                strict_vm_ha=True,
                operation_id=operation_id,
            )
            if not created:
                raise RuntimeError("VM-HA replacement passive Compute was not created")
            occupant = self._get_ha_instance_by_name(client, passive_name)
        replacement_compute_id = self._resource_id(occupant)
        if (
            occupant is None
            or not replacement_compute_id
            or replacement_compute_id == retired_compute_id
            or self._vm_ha_accepted_resource_ids.get(create_compute_effect)
            != replacement_compute_id
        ):
            raise RuntimeError("VM-HA replacement passive Compute identity is invalid")
        replacement_compute = occupant
        from .security_groups import verify_desired

        verify_desired(client, replacement_compute, spec.security_group_ids)
        self._complete_vm_ha_effect(
            create_compute_effect,
            resource_updates={
                vm_ha_passive_replacement_binding_key(
                    "compute",
                    passive_name,
                    replacement_cycle,
                ): replacement_compute_id,
            },
        )
        replacement_public_ip = self._vm_public_ip_from_object(replacement_compute)
        if not replacement_public_ip:
            replacement_public_ip = vm_ips.get(passive_name)
        if not replacement_public_ip:
            raise RuntimeError("VM-HA replacement passive has no public IP")
        self._wait_for_vm_ha_member_ssh(
            passive_name,
            replacement_public_ip,
            username=(
                spec.vm_spec.get("ssh_username") or os.environ.get("VPNGW_SSH_USER", "ubuntu")
            ),
        )

    def ensure_group(
        self,
        spec: GatewayGroupSpec,
        recreate: bool = False,
        local_prefixes: list[str] | None = None,
    ) -> dict[str, str]:
        """Ensure gateway VMs exist per spec.

        Pseudocode for Nebius SDK integration:
        - client = InstanceServiceClient(auth=...)
        - existing = client.list(filter=name prefix)
        - create missing, skip existing
        - existing replacements require the staged replacement coordinator
        - attach public IPs according to spec.external_ips
        - set network interface subnet to spec.vm_spec.vpn_subnet_id

        Args:
            spec: Gateway group specification
            recreate: Whether to recreate existing VMs
            local_prefixes: Optional list of local VPC prefixes for firewall configuration

        Returns:
            Dict mapping VM names to their public IP addresses
        """
        print(
            f"[VMManager] ensure_group name={spec.name} count={spec.instance_count} region={spec.region} recreate={recreate}"
        )
        vm_ips: dict[str, str] = {}
        try:
            print(
                f"[VMManager] Using project_id={self.project_id} "
                f"region={self.region or spec.region}"
            )
        except Exception:
            pass
        client = self._get_client()
        if spec.vm_ha is not None:
            self._vm_ha_effect_spec = spec
            self._vm_ha_effect_prefixes = local_prefixes

        try:
            if client is not None:
                cloud = self._optional_cloud(client)
                vm_ha_existing: dict[str, tuple[t.Any, str]] = {}
                gateway_ssh_cloud_inits: dict[str, str] = {}
                if spec.vm_ha is not None:
                    vm_ha_existing = self._discover_vm_ha_members(client, spec)
                    self.verify_vm_ha_existing_identities(
                        {name: public_ip for name, (_, public_ip) in vm_ha_existing.items()},
                        username=(
                            spec.vm_spec.get("ssh_username")
                            or os.environ.get("VPNGW_SSH_USER", "ubuntu")
                        ),
                    )
                    gateway_ssh_cloud_inits = self._prepare_gateway_ssh_enrollment_cloud_inits(
                        spec,
                        local_prefixes,
                        set(vm_ha_existing),
                        recreate,
                    )
                    self._require_vm_ha_member_snapshot(
                        client,
                        spec,
                        vm_ha_existing,
                    )
                    if self._vm_ha_journal is None:
                        raise RuntimeError(
                            "VM-HA provisioning requires a durable lifecycle transaction"
                        )
                    self._verify_vm_ha_transaction_preconditions(spec, local_prefixes)
                    existing = [vm_obj for vm_obj, _ in vm_ha_existing.values()]
                else:
                    existing = self._discover_existing_instances(client, spec)
                    if self._ssh_policy is not None:
                        existing_names = {instance.name for instance in existing}
                        gateway_ssh_cloud_inits = self._prepare_gateway_ssh_enrollment_cloud_inits(
                            spec,
                            local_prefixes,
                            existing_names,
                            recreate,
                        )

                print(self._existing_instances_message(len(existing), recreate=recreate))

                preserved_allocations: dict[str, list[str]] = {}
                if recreate and existing:
                    raise RuntimeError(
                        "Existing gateways require the approved staged replacement transaction; "
                        "delete-first recreation is not supported"
                    )

                if spec.vm_ha is not None:
                    self._require_vm_ha_member_snapshot(
                        client,
                        spec,
                        {} if recreate else vm_ha_existing,
                    )

                provisioning: VMProvisioningConfig | None = None
                if spec.vm_ha is not None:
                    provisioning = self._build_vm_provisioning_config(
                        client,
                        spec,
                        local_prefixes,
                    )
                    self._ensure_vm_ha_shared_allocation(
                        cloud,
                        spec,
                        provisioning.subnet_id,
                    )
                    initial_enforced_targets = self._prepare_initial_enforced_tables(client)
                    route_effect = "resolve-authoritative-route-targets"
                    self._begin_vm_ha_effect(route_effect)
                    self._vm_ha_route_targets = (
                        initial_enforced_targets
                        or self._resolve_vm_ha_route_targets(client, spec, local_prefixes)
                    )
                    self._complete_vm_ha_effect(route_effect)
                for i in range(spec.instance_count):
                    inst_name = f"{spec.name}-{i}"
                    if spec.vm_ha is not None:
                        expected_vm_exists: bool | None = (
                            False if recreate else inst_name in vm_ha_existing
                        )
                        needs_provisioning = recreate or not expected_vm_exists
                    else:
                        expected_vm_exists = None
                        needs_provisioning = not self._instance_exists(client, inst_name)
                    if needs_provisioning and provisioning is None:
                        provisioning = self._build_vm_provisioning_config(
                            client,
                            spec,
                            local_prefixes,
                        )
                    instance_provisioning = provisioning
                    if needs_provisioning and self._ssh_policy is not None:
                        if (
                            provisioning is None
                            or f"{spec.name}-{i}" not in gateway_ssh_cloud_inits
                        ):
                            raise RuntimeError(
                                "Gateway SSH enrollment cloud-init was not prevalidated"
                            )
                        instance_provisioning = replace(
                            provisioning,
                            cloud_init=gateway_ssh_cloud_inits[f"{spec.name}-{i}"],
                        )
                    self._provision_instance(
                        client,
                        cloud,
                        spec,
                        i,
                        recreate,
                        instance_provisioning,
                        preserved_allocations,
                        vm_ips,
                        expected_vm_exists=expected_vm_exists,
                    )
                if spec.vm_ha is not None:
                    active_index = spec.vm_ha.active_instance_index
                    active_name = f"{spec.name}-{active_index}"
                    active = self._get_ha_instance_by_name(client, active_name)
                    active_id = self._resource_id(active)
                    active_interfaces = active.interfaces
                    if not active_id or len(active_interfaces) != 1:
                        raise RuntimeError("VM-HA active Compute/NIC identity is unavailable")
                    active_nic_name = active_interfaces[0].name
                    if not active_nic_name or not self._vm_ha_shared_allocation_id:
                        raise RuntimeError("VM-HA active attachment identity is incomplete")
                    self._attach_vm_ha_shared_allocation_initially(
                        allocation_id=self._vm_ha_shared_allocation_id,
                        active_compute_id=active_id,
                        active_network_interface_name=active_nic_name,
                    )
            else:
                if spec.vm_ha is not None:
                    raise RuntimeError("VM-HA provisioning requires the Nebius SDK")
                self._log_scaffold_mode_instances(spec)
        except Exception as e:
            if spec.vm_ha is not None:
                self._private_alloc_ids.clear()
                self._vm_ha_shared_allocation_id = None
                self._vm_ha_route_targets = None
                raise RuntimeError(f"VM-HA provisioning failed closed: {e}") from e
            if self._ssh_policy is not None or recreate:
                raise RuntimeError(f"Gateway provisioning failed closed: {e}") from e
            print(f"[VMManager] ensure_group failed: {e}. Proceeding in scaffold mode.")

        if spec.vm_ha is not None:
            try:
                if client is None:
                    raise RuntimeError("VM-HA provisioning requires the Nebius SDK")
                binding_effect = "construct-authoritative-runtime-binding"
                self._begin_vm_ha_effect(binding_effect)
                binding = self._build_vm_ha_runtime_binding(client, spec)
                self._complete_vm_ha_effect(
                    binding_effect,
                    resource_updates={
                        "route-runtime-id": binding.route_runtime_id,
                        **credential_bindings_from_runtime(binding),
                    },
                )
            except Exception as e:
                self._private_alloc_ids.clear()
                self._vm_ha_shared_allocation_id = None
                self._vm_ha_route_targets = None
                raise RuntimeError(f"VM-HA runtime binding failed closed: {e}") from e
            return VMProvisioningResult(vm_ips, vm_ha_runtime_binding=binding)
        return vm_ips

    @staticmethod
    def _normalize_ip_value(ip_value: str | None) -> str | None:
        if not ip_value:
            return None
        return str(ip_value).strip().split("/")[0]

    def _allocation_ip_from_obj(self, alloc_obj: ObservedAllocation) -> str | None:
        candidates = (
            (alloc_obj.legacy_public_address or "") if alloc_obj.public else "",
            alloc_obj.requested_cidr if alloc_obj.public else "",
            alloc_obj.allocated_cidr,
        )
        for candidate in candidates:
            if candidate:
                normalized = self._normalize_ip_value(candidate)
                if normalized:
                    return normalized
        return None

    def _list_allocations_by_ip(
        self,
        cloud: CloudServices,
        *,
        fail_closed: bool = False,
    ) -> dict[str, t.Any]:
        try:
            mapping: dict[str, t.Any] = {}
            allocations = cloud.vpc.list_allocations(
                project_id=self.project_id or "", context="Public allocation"
            )
            for allocation in allocations:
                full_allocation = allocation
                ip_value = self._allocation_ip_from_obj(full_allocation)
                if not ip_value:
                    full_allocation = self._hydrate_allocation(cloud, allocation)
                    ip_value = self._allocation_ip_from_obj(full_allocation)
                if not ip_value:
                    continue
                existing = mapping.get(ip_value)
                if (
                    fail_closed
                    and existing is not None
                    and self._resource_id(existing) != self._resource_id(full_allocation)
                ):
                    raise RuntimeError("Multiple public allocations report the same address")
                mapping[ip_value] = full_allocation
            return mapping
        except Exception as error:
            raise RuntimeError("Public allocations could not be listed") from error

    @staticmethod
    def _allocation_state(alloc_obj: ObservedAllocation) -> str | None:
        return None if alloc_obj.state == "STATE_UNSPECIFIED" else alloc_obj.state

    @classmethod
    def _allocation_has_stable_assignment_state(cls, alloc_obj: ObservedAllocation) -> bool:
        """Accept only provider-stable states with a matching assignment shape."""

        state = cls._allocation_state(alloc_obj)
        normalized_state = state.rsplit(".", 1)[-1].upper() if state else ""
        attached = cls._allocation_is_attached(alloc_obj)
        return (normalized_state == "ALLOCATED" and not attached) or (
            normalized_state == "ASSIGNED" and attached
        )

    @staticmethod
    def _allocation_is_attached(alloc_obj: ObservedAllocation) -> bool:
        return bool(
            (alloc_obj.interface is not None and alloc_obj.interface.instance_id)
            or alloc_obj.load_balancer_id
        )

    def _wait_for_allocation_release(
        self,
        cloud: CloudServices,
        desired_ip: str,
        *,
        fail_closed: bool = False,
    ) -> dict[str, t.Any]:
        print(
            f"[VMManager] Allocation {desired_ip} appears to be releasing. Waiting up to 10s before retry..."
        )
        allocations_by_ip: dict[str, t.Any] = {}
        for _ in range(5):
            time.sleep(2)
            allocations_by_ip = self._list_allocations_by_ip(
                cloud,
                fail_closed=fail_closed,
            )
            alloc_obj = allocations_by_ip.get(desired_ip)
            if alloc_obj is None:
                break
            state = self._allocation_state(alloc_obj)
            if not state or not any(
                token in state.lower() for token in ("delet", "releas", "pending")
            ):
                break
        return allocations_by_ip

    @staticmethod
    def _desired_requested_ip(
        desired_matrix: list[list[str]],
        instance_index: int,
        nic_index: int,
    ) -> str | None:
        if instance_index >= len(desired_matrix):
            return None
        row = desired_matrix[instance_index]
        if not isinstance(row, list) or nic_index >= len(row):
            return None
        return row[nic_index] if row[nic_index] else None

    def _resolve_prepared_public_allocation(
        self,
        cloud: CloudServices,
        subnet_id: str,
        alloc_name: str,
        desired_ip: str | None,
        allocations_by_ip: dict[str, t.Any],
        *,
        strict: bool = False,
        expected_attachment: tuple[str, str] | None = None,
    ) -> tuple[t.Any | None, dict[str, t.Any]]:
        alloc_obj = None

        if desired_ip:
            alloc_obj, allocations_by_ip = self._find_requested_public_allocation(
                cloud,
                alloc_name,
                desired_ip,
                allocations_by_ip,
                strict=strict,
                expected_attachment=expected_attachment,
            )
            if alloc_obj is not None:
                alloc_obj = self._require_public_allocation_in_gateway_subnet(
                    cloud,
                    alloc_obj,
                    subnet_id,
                    desired_ip,
                )
        else:
            by_name = self._get_allocation_by_name(
                cloud,
                alloc_name,
                strict=strict,
            )
            if by_name is not None:
                alloc_obj = by_name

        if alloc_obj is None:
            return None, allocations_by_ip

        alloc_ip = self._resolve_known_allocation_ip(cloud, alloc_obj)
        if not desired_ip:
            # The requested-IP branch above already verified this allocation
            # against the gateway subnet.
            alloc_obj = self._require_public_allocation_in_gateway_subnet(
                cloud,
                alloc_obj,
                subnet_id,
                alloc_ip,
            )
        if desired_ip and alloc_ip and alloc_ip != desired_ip:
            print(
                f"[VMManager] Note: Allocation {alloc_name} has IP {alloc_ip} which differs from requested {desired_ip}."
            )

        return alloc_obj, allocations_by_ip

    def _create_prepared_public_allocation(
        self,
        cloud: CloudServices,
        subnet_id: str,
        alloc_name: str,
        desired_ip: str | None,
        allocations_by_ip: dict[str, t.Any],
        *,
        strict: bool = False,
        expected_attachment: tuple[str, str] | None = None,
    ) -> ObservedAllocation:
        request = create_allocation_request(
            self.project_id or "", alloc_name, subnet_id, public=True, cidr=desired_ip or "/32"
        )
        create_error = None
        try:
            operation = cloud.operations.submit(request)
            wait_workstation(operation, required=not strict)
            if strict and operation_outcome(operation) is not OperationOutcome.SUCCEEDED:
                raise RuntimeError("Public allocation creation operation reported failure")
        except OperationIdentityError:
            raise
        except Exception as error:
            create_error = error

        allocation = self._get_allocation_by_name(cloud, alloc_name, strict=strict)
        if allocation is None and create_error is not None:
            if failure_kind(create_error) is not FailureKind.ALREADY_EXISTS:
                raise RuntimeError(
                    f"Failed to create public IP allocation {alloc_name}"
                ) from create_error
            allocation = self._get_allocation_by_name(cloud, alloc_name, strict=strict)

        expected_name = alloc_name
        if allocation is None and desired_ip:
            allocation = allocations_by_ip.get(desired_ip)
            if allocation is not None:
                expected_name = allocation.name
        if allocation is None:
            raise RuntimeError(
                f"Failed to fetch allocation {alloc_name} after creation."
            ) from create_error

        allocation = self._require_public_allocation_in_gateway_subnet(
            cloud, allocation, subnet_id, desired_ip
        )
        if (
            not allocation.id
            or allocation.name != expected_name
            or allocation.parent_id != (self.project_id or "")
            or not allocation.public
            or (create_error is not None and allocation.requested_subnet_id != subnet_id)
        ):
            raise RuntimeError(f"Public allocation {alloc_name} has a foreign resource shape")
        if desired_ip:
            allocation = self._validate_requested_public_allocation(
                cloud,
                allocation,
                desired_ip=desired_ip,
                alloc_name=alloc_name,
                require_resolved_ip=create_error is not None,
                expected_attachment=expected_attachment,
            )
        return allocation

    def _resolve_prepared_public_ip(
        self,
        cloud: CloudServices,
        alloc_obj: t.Any,
        alloc_name: str,
        desired_ip: str | None,
    ) -> str:
        alloc_id = self._resource_id(alloc_obj)
        if not alloc_id:
            if desired_ip:
                return desired_ip
            raise RuntimeError(f"Allocation {alloc_name} returned no id.")

        alloc_ip = self._allocation_ip_from_obj(alloc_obj)
        if alloc_ip:
            return alloc_ip

        for _ in range(3):
            alloc_ip = self.get_allocation_ip(alloc_id)
            if alloc_ip:
                return alloc_ip
            try:
                alloc_obj = cloud.vpc.get_allocation(allocation_id=alloc_id)
            except Exception:
                alloc_obj = None
            alloc_ip = self._allocation_ip_from_obj(alloc_obj) if alloc_obj else None
            if alloc_ip:
                return alloc_ip
            time.sleep(1)

        if desired_ip:
            return desired_ip
        raise RuntimeError(f"Allocation {alloc_name} returned no IP address (API may be delayed).")

    def _strict_allocation_by_id(
        self, cloud: CloudServices, allocation_id: str
    ) -> ObservedAllocation:
        try:
            allocation = cloud.vpc.get_allocation(
                allocation_id=allocation_id, policy=WORKSTATION_EXACT_READ
            )
        except NebiusIdentityError:
            raise RuntimeError("Public allocation changed identity during reread") from None
        except Exception as error:
            raise RuntimeError("Public allocation could not be reread by identity") from error
        if allocation.parent_id != (self.project_id or ""):
            raise RuntimeError("Public allocation changed identity during reread")
        return allocation

    def _preparation_instance_ids(
        self,
        client: CloudServices,
        spec: GatewayGroupSpec,
    ) -> dict[int, str | None]:
        project_id = self.project_id or ""
        identities: dict[int, str | None] = {}
        for index in range(spec.instance_count):
            name = f"{spec.name}-{index}"
            try:
                instance = client.compute.get_instance_by_name(
                    project_id=project_id, name=name, policy=WORKSTATION_EXACT_READ
                )
            except NebiusIdentityError:
                raise RuntimeError(f"Gateway VM {name!r} returned an inexact identity") from None
            except Exception as error:
                raise RuntimeError(
                    f"Gateway VM {name!r} could not be classified for allocation reuse"
                ) from error
            identities[index] = instance.id if instance is not None else None
        return identities

    def _validate_prepared_public_allocation(
        self,
        cloud: CloudServices,
        allocation: ObservedAllocation,
        *,
        subnet_id: str,
        desired_ip: str | None,
        expected_attachment: tuple[str, str] | None,
        expected_resource_version: int | None = None,
    ) -> tuple[ObservedAllocation, str]:
        allocation_id = self._resource_id(allocation)
        if not allocation_id:
            raise RuntimeError("Public allocation has no authoritative identity")
        allocation = self._strict_allocation_by_id(cloud, allocation_id)
        resource_version = allocation.resource_version
        if expected_resource_version is not None and resource_version != expected_resource_version:
            raise RuntimeError("Selected public allocation changed after it was displayed")
        if allocation.parent_id != (self.project_id or ""):
            raise RuntimeError("Public allocation belongs to a different project")
        if not allocation.public:
            raise RuntimeError("Selected allocation is not exclusively public IPv4")
        if allocation.requested_subnet_id != subnet_id:
            raise RuntimeError("Public allocation belongs to a different subnet")
        if not self._allocation_has_stable_assignment_state(allocation):
            raise RuntimeError("Public allocation is not stably allocated")
        address = self._resolve_known_allocation_ip(cloud, allocation)
        if not address:
            raise RuntimeError("Public allocation address could not be resolved")
        if desired_ip and address != self._normalize_ip_value(desired_ip):
            raise RuntimeError("Public allocation address changed after selection")
        self._validate_requested_public_allocation(
            cloud,
            allocation,
            desired_ip=address,
            alloc_name=self._allocation_name(allocation),
            require_resolved_ip=True,
            expected_attachment=expected_attachment,
        )
        return allocation, address

    def list_eligible_public_allocations(
        self,
        spec: GatewayGroupSpec,
        *,
        subnet_id: str,
    ) -> list[PublicAllocationCandidate]:
        """Return stable exact-subnet allocations suitable for interactive reuse."""

        client = self._get_client()
        if client is None:
            raise RuntimeError("Nebius SDK client not available; cannot list public allocations.")
        instance_ids = self._preparation_instance_ids(client, spec)
        index_by_instance_id = {
            instance_id: index
            for index, instance_id in instance_ids.items()
            if instance_id is not None
        }
        candidates: list[PublicAllocationCandidate] = []
        listed_allocations = client.vpc.list_allocations(
            project_id=self.project_id or "", context="Public allocation"
        )
        for listed in listed_allocations:
            allocation_id = self._resource_id(listed)
            if not allocation_id:
                raise RuntimeError("Public allocation inventory contains an unidentified resource")
            allocation = self._strict_allocation_by_id(client, allocation_id)
            if (
                allocation.parent_id != (self.project_id or "")
                or not allocation.public
                or allocation.requested_subnet_id != subnet_id
            ):
                continue
            if not self._allocation_has_stable_assignment_state(allocation):
                continue
            resource_version = allocation.resource_version
            if resource_version < 1:
                continue
            address = self._resolve_known_allocation_ip(client, allocation)
            if not address:
                continue
            assigned_instance_index: int | None = None
            assigned_nic_index: int | None = None
            if self._allocation_is_attached(allocation):
                assignment = allocation.interface
                assigned_instance_id = assignment.instance_id if assignment is not None else ""
                assigned_nic_name = assignment.name if assignment is not None else ""
                assigned_instance_index = index_by_instance_id.get(assigned_instance_id)
                match = re.fullmatch(r"eth([0-9]+)", assigned_nic_name)
                if assigned_instance_index is None or match is None:
                    continue
                assigned_nic_index = int(match.group(1))
                if assigned_nic_index != 0:
                    continue
            candidates.append(
                PublicAllocationCandidate(
                    allocation_id=allocation_id,
                    name=self._allocation_name(allocation),
                    address=address,
                    resource_version=resource_version,
                    assigned_instance_index=assigned_instance_index,
                    assigned_nic_index=assigned_nic_index,
                )
            )
        return sorted(candidates, key=lambda item: (item.address, item.allocation_id))

    def verify_selected_public_allocations(
        self,
        spec: GatewayGroupSpec,
        *,
        subnet_id: str,
        selections: t.Mapping[tuple[int, int], PublicAllocationCandidate],
    ) -> None:
        client = self._get_client()
        if client is None:
            raise RuntimeError("Nebius SDK client not available; cannot verify allocations.")
        instance_ids = self._preparation_instance_ids(client, spec)
        selected_ids: set[str] = set()
        for (instance_index, nic_index), candidate in selections.items():
            if candidate.resource_version < 1:
                raise RuntimeError("Selected public allocation has no authoritative version")
            if candidate.allocation_id in selected_ids:
                raise RuntimeError("The same public allocation was selected more than once")
            selected_ids.add(candidate.allocation_id)
            expected_instance_id = instance_ids.get(instance_index)
            expected_attachment = (
                (expected_instance_id, f"eth{nic_index}")
                if expected_instance_id is not None
                else None
            )
            allocation = self._strict_allocation_by_id(
                client,
                candidate.allocation_id,
            )
            self._validate_prepared_public_allocation(
                client,
                allocation,
                subnet_id=subnet_id,
                desired_ip=candidate.address,
                expected_attachment=expected_attachment,
                expected_resource_version=candidate.resource_version,
            )

    def _prepare_public_allocations_for_subnet(
        self,
        client: CloudServices,
        spec: GatewayGroupSpec,
        subnet_id: str,
        *,
        instance_indices: t.Collection[int],
        desired_external_ips: list[list[str]] | None,
        require_unattached: bool,
        strict: bool = False,
    ) -> dict[int, list[str]]:
        selected_indices = tuple(sorted(set(instance_indices)))
        if not selected_indices:
            return {}
        invalid_indices = [
            index for index in selected_indices if index < 0 or index >= spec.instance_count
        ]
        if invalid_indices:
            raise ValueError(
                "Public allocation instance indices are outside the gateway group: "
                + ", ".join(str(index) for index in invalid_indices)
            )

        # CURRENT PLATFORM LIMITATION: num_nics=1 (enforced elsewhere on apply).
        num_nics = int(spec.vm_spec.get("num_nics", 1))
        if num_nics > 1:
            print(
                f"[VMManager] WARNING: num_nics={num_nics} but current platform only supports 1 NIC. Using num_nics=1."
            )
            num_nics = 1

        desired_matrix = desired_external_ips or []
        desired_any = any(
            self._desired_requested_ip(desired_matrix, index, nic_index)
            for index in selected_indices
            for nic_index in range(num_nics)
        )
        allocations_by_ip = (
            self._list_allocations_by_ip(client, fail_closed=strict) if desired_any else {}
        )
        preparation_instance_ids = self._preparation_instance_ids(client, spec) if strict else {}
        allocated_by_instance: dict[int, list[str]] = {}

        for inst_index in selected_indices:
            inst_name = f"{spec.name}-{inst_index}"
            inst_ips: list[str] = []
            for nic_index in range(num_nics):
                nic_name = f"eth{nic_index}"
                alloc_name = f"{inst_name}-{nic_name}-ip"
                expected_instance_id = preparation_instance_ids.get(inst_index)
                expected_attachment = (
                    (expected_instance_id, nic_name) if expected_instance_id is not None else None
                )
                desired_ip = self._normalize_ip_value(
                    self._desired_requested_ip(desired_matrix, inst_index, nic_index)
                )
                if strict:
                    alloc_obj, allocations_by_ip = self._resolve_prepared_public_allocation(
                        client,
                        subnet_id,
                        alloc_name,
                        desired_ip,
                        allocations_by_ip,
                        strict=True,
                        expected_attachment=expected_attachment,
                    )
                else:
                    alloc_obj, allocations_by_ip = self._resolve_prepared_public_allocation(
                        client,
                        subnet_id,
                        alloc_name,
                        desired_ip,
                        allocations_by_ip,
                    )
                if alloc_obj is None:
                    if strict:
                        alloc_obj = self._create_prepared_public_allocation(
                            client,
                            subnet_id,
                            alloc_name,
                            desired_ip,
                            allocations_by_ip,
                            strict=True,
                            expected_attachment=expected_attachment,
                        )
                    else:
                        alloc_obj = self._create_prepared_public_allocation(
                            client,
                            subnet_id,
                            alloc_name,
                            desired_ip,
                            allocations_by_ip,
                        )

                resolved_ip = self._resolve_prepared_public_ip(
                    client,
                    alloc_obj,
                    alloc_name,
                    desired_ip,
                )
                if strict:
                    alloc_obj, resolved_ip = self._validate_prepared_public_allocation(
                        client,
                        alloc_obj,
                        subnet_id=subnet_id,
                        desired_ip=desired_ip or resolved_ip,
                        expected_attachment=expected_attachment,
                    )
                if require_unattached:
                    alloc_obj = self._hydrate_allocation(client, alloc_obj)
                    if alloc_obj is None:
                        raise RuntimeError(
                            f"Passive public allocation {alloc_name} has a foreign resource shape"
                        )
                    state = self._allocation_state(alloc_obj)
                    if (
                        self._allocation_name(alloc_obj) != alloc_name
                        or alloc_obj.parent_id != (self.project_id or "")
                        or not alloc_obj.public
                        or alloc_obj.requested_subnet_id != subnet_id
                    ):
                        raise RuntimeError(
                            f"Passive public allocation {alloc_name} has a foreign resource shape"
                        )
                    if not state or state.rsplit(".", 1)[-1].upper() != "ALLOCATED":
                        raise RuntimeError(
                            f"Passive public allocation {alloc_name} is not stably allocated"
                        )
                    self._validate_requested_public_allocation(
                        client,
                        alloc_obj,
                        desired_ip=resolved_ip,
                        alloc_name=alloc_name,
                        require_resolved_ip=True,
                    )
                inst_ips.append(resolved_ip)
            allocated_by_instance[inst_index] = inst_ips

        return allocated_by_instance

    def prepare_public_allocations(
        self,
        spec: GatewayGroupSpec,
        *,
        instance_indices: t.Collection[int],
        desired_external_ips: list[list[str]] | None = None,
        require_unattached: bool = False,
    ) -> dict[int, list[str]]:
        """Ensure networking and reserve public allocations only for selected instances."""

        client = self._get_client()
        if client is None:
            raise RuntimeError("Nebius SDK client not available; cannot prepare network.")
        subnet_id = self._ensure_vpngw_subnet(client, spec)
        if not subnet_id:
            raise RuntimeError("Failed to resolve or create the dedicated gateway subnet.")
        self._ensure_vpngw_route_table(client, subnet_id)
        return self._prepare_public_allocations_for_subnet(
            client,
            spec,
            subnet_id,
            instance_indices=instance_indices,
            desired_external_ips=desired_external_ips,
            require_unattached=require_unattached,
        )

    def prepare_network_foundation(self, spec: GatewayGroupSpec) -> str:
        """Converge and verify the subnet and its required default-egress route."""

        client = self._get_client()
        if client is None:
            raise RuntimeError("Nebius SDK client not available; cannot prepare network.")
        subnet_id = self._ensure_vpngw_subnet(client, spec, strict=True)
        if not subnet_id:
            raise RuntimeError("Failed to resolve or create the dedicated gateway subnet.")
        self._ensure_vpngw_route_table(client, subnet_id)
        return subnet_id

    def prepare_public_allocations_in_subnet(
        self,
        spec: GatewayGroupSpec,
        *,
        subnet_id: str,
        desired_external_ips: list[list[str]] | None,
    ) -> list[list[str]]:
        """Converge and verify the complete public-allocation matrix in a prepared subnet."""

        client = self._get_client()
        if client is None:
            raise RuntimeError("Nebius SDK client not available; cannot prepare allocations.")
        allocated_by_instance = self._prepare_public_allocations_for_subnet(
            client,
            spec,
            subnet_id,
            instance_indices=range(spec.instance_count),
            desired_external_ips=desired_external_ips,
            require_unattached=False,
            strict=True,
        )
        return [allocated_by_instance[index] for index in range(spec.instance_count)]

    def prepare_network(
        self,
        spec: GatewayGroupSpec,
        *,
        allocate_ips: bool = True,
        desired_external_ips: list[list[str]] | None = None,
    ) -> list[list[str]]:
        """Ensure the dedicated gateway subnet exists and optionally reserve public IP allocations.

        Returns a list of public IPs per instance (list-of-lists, NIC order).
        """
        subnet_id = self.prepare_network_foundation(spec)

        if not allocate_ips:
            return []

        return self.prepare_public_allocations_in_subnet(
            spec,
            subnet_id=subnet_id,
            desired_external_ips=desired_external_ips,
        )

    def _resolve_gateway_network(
        self,
        client: CloudServices,
        spec: GatewayGroupSpec,
        *,
        report_selection: bool = False,
        strict: bool = False,
    ) -> tuple[ObservedNetwork, str, str]:
        if not spec.network_id and report_selection:
            self._report_gateway_network_once(
                "[VMManager] No gateway_group.network_id in YAML, auto-discovering network..."
            )
        try:
            selection = client.vpc.resolve_gateway_network(
                project_id=self.project_id or "",
                network_id=spec.network_id or None,
                gateway_subnet_name=None,
                policy=WORKSTATION_READ,
            )
        except NetworkResolutionError as error:
            reason = error.reason
            if reason == "explicit-unreadable":
                raise RuntimeError(
                    f"[VMManager] Specified network_id '{spec.network_id}' could not be read."
                ) from error
            if reason == "explicit-inexact":
                raise RuntimeError(
                    "[VMManager] Specified network lookup returned an inexact identity."
                ) from error
            if reason in ("default-unavailable", "default-inexact"):
                raise RuntimeError(
                    "default-network could not be classified during VPC auto-discovery"
                ) from error
            if reason == "no-networks":
                raise RuntimeError(
                    "[VMManager] No networks found in project. "
                    "Please create a network or specify gateway_group.network_id in YAML."
                ) from error
            if reason == "ambiguous":
                raise RuntimeError(
                    f"[VMManager] Multiple networks found in project: {', '.join(error.names)}. "
                    "Please specify which network to use by setting gateway_group.network_id in your YAML config."
                ) from error
            if reason == "missing-id":
                raise RuntimeError("[VMManager] Resolved network is missing an id.") from error
            if reason == "foreign-project":
                raise RuntimeError(
                    "[VMManager] Resolved network belongs to a different project."
                ) from error
            raise

        if report_selection:
            if selection.source == "explicit":
                self._report_gateway_network_once(
                    f"[VMManager] Using network from YAML: {spec.network_id}"
                )
            elif selection.source == "default-network":
                found_message = "[VMManager] Found default-network, using it"
                first_report = found_message not in self._reported_gateway_network_messages
                self._report_gateway_network_once(found_message)
                if first_report:
                    try:
                        others = client.vpc.other_network_names(
                            project_id=self.project_id or "",
                            selected_id=selection.network_id,
                            policy=WORKSTATION_READ,
                        )
                    except NebiusPaginationError:
                        # The warning is advisory: it must not fail a resolution that succeeded.
                        self._report_gateway_network_once(
                            "[VMManager] Warning: could not list other networks; "
                            "set gateway_group.network_id to choose explicitly."
                        )
                    else:
                        if others:
                            self._report_gateway_network_once(
                                f"[VMManager] Warning: project also has network(s) "
                                f"{', '.join(others)}; "
                                "set gateway_group.network_id to choose explicitly."
                            )
            else:
                self._report_gateway_network_once(
                    f"[VMManager] Found single custom network: {selection.name}, using it"
                )

        if spec.additional_workload_project_ids:
            client.vpc.verify_workload_projects(
                gateway_project=self.project_id or "",
                additional_project_ids=spec.additional_workload_project_ids,
                tenant_id=self.tenant_id or "",
                region_id=spec.region,
                network=selection.network,
                policy=WORKSTATION_READ,
            )
        return (
            selection.network,
            selection.network_id,
            selection.name or "default-network",
        )

    def _find_gateway_subnet(
        self,
        client: CloudServices,
        network_id: str,
        subnet_name: str,
        *,
        strict: bool = False,
    ) -> ObservedSubnet | None:
        project_id = self.project_id or ""
        try:
            candidate = client.vpc.get_subnet_by_name(
                project_id=project_id, name=subnet_name, policy=WORKSTATION_EXACT_READ
            )
        except NebiusIdentityError:
            raise RuntimeError(
                f"Gateway subnet {subnet_name!r} returned an inexact identity."
            ) from None
        except Exception as error:
            raise RuntimeError(
                f"Failed to classify gateway subnet {subnet_name!r} by name."
            ) from error
        del strict
        if candidate is not None and not Scope(project_id).includes_subnet(
            candidate, network_id=network_id
        ):
            raise RuntimeError(f"Gateway subnet {subnet_name!r} returned an inexact identity.")
        return candidate

    def _validate_existing_gateway_subnet(
        self,
        subnet_obj: ObservedSubnet,
        subnet_name: str,
        desired_network: ipaddress.IPv4Network | None,
        desired_prefix_length: int,
    ) -> ipaddress.IPv4Network:
        subnet_networks = self._extract_explicit_subnet_networks(subnet_obj)
        if subnet_obj.private_pools.use_network_pools:
            raise ValueError(
                f"{subnet_name} exists but uses parent network pools (use_network_pools=true). "
                "Dedicated gateway subnets must use explicit private pools. "
                "Please delete the subnet manually and rerun the command."
            )
        if len(subnet_networks) != 1:
            raise ValueError(
                f"{subnet_name} must have exactly one explicit private CIDR. "
                f"Found {len(subnet_networks)} explicit CIDR(s): "
                + ", ".join(str(network) for network in subnet_networks)
            )

        existing_network = subnet_networks[0]
        if desired_network and existing_network != desired_network:
            raise ValueError(
                f"{subnet_name} exists with CIDR {existing_network}, but the config requires "
                f"{desired_network}. Delete the subnet manually and rerun the command."
            )
        # prefix_length controls creation only. When CIDR is omitted, an existing
        # exact-name subnet owns its already established explicit CIDR.
        del desired_prefix_length
        return existing_network

    def _list_existing_subnet_networks(
        self,
        client: CloudServices,
        network_id: str,
    ) -> list[ipaddress.IPv4Network]:
        existing_networks: list[ipaddress.IPv4Network] = []
        for subnet in client.vpc.list_subnets_on(network_id=network_id):
            existing_networks.extend(self._extract_explicit_subnet_networks(subnet))
        return existing_networks

    def _select_gateway_subnet_cidr(
        self,
        client: CloudServices,
        network_obj: ObservedNetwork,
        network_id: str,
        desired_network: ipaddress.IPv4Network | None,
        desired_prefix_length: int,
        network_name: str,
        *,
        strict: bool = False,
    ) -> str:
        existing_subnet_networks = self._list_existing_subnet_networks(client, network_id)
        if desired_network is not None:
            if any(desired_network.overlaps(existing) for existing in existing_subnet_networks):
                raise RuntimeError(
                    f"Requested gateway subnet CIDR {desired_network} overlaps with an existing explicit subnet in the target network."
                )
            self._ensure_network_pool_contains_cidr(
                client,
                network_obj,
                desired_network,
                strict=strict,
            )
            return str(desired_network)

        network_pool_cidrs = []
        for _, pool_obj in self._get_network_private_pools(client, network_obj):
            network_pool_cidrs.extend(self._pool_networks(pool_obj))

        cidr_to_use = self._find_first_free_subnet_cidr(
            network_pool_cidrs,
            existing_subnet_networks,
            prefix_length=desired_prefix_length,
        )
        if cidr_to_use:
            return cidr_to_use

        raise RuntimeError(
            f"Failed to calculate a free /{desired_prefix_length} gateway subnet in network '{network_name}'. "
            "Extend the network pool or specify gateway_group.subnet.cidr explicitly."
        )

    def _create_gateway_subnet(
        self,
        client: CloudServices,
        subnet_name: str,
        network_id: str,
        cidr_to_use: str,
    ) -> ObservedSubnet | None:
        from ..nebius.network_requests import create_subnet

        print(f"[VMManager] Creating gateway subnet '{subnet_name}' with CIDR {cidr_to_use}")
        request = create_subnet(self.project_id or "", subnet_name, network_id, cidr_to_use)
        # The submission's wait() reports acceptance only. Settle the accepted
        # operation itself; the subnet is read back only after terminal success.
        operation = client.operations.submit(request)
        outcome = wait_for_terminal_outcome(
            operation, wait=self._sync_operation, context="Gateway subnet creation"
        )
        if outcome is OperationOutcome.FAILED:
            raise RuntimeError("Gateway subnet creation operation reported failure")

        subnet = self._find_gateway_subnet(
            client,
            network_id,
            subnet_name,
            strict=True,
        )
        if subnet is not None:
            print(f"[VMManager] ✓ Subnet '{subnet_name}' created successfully")
            if subnet.private_pools.use_network_pools:
                raise RuntimeError(
                    f"[VMManager] CRITICAL: Subnet '{subnet_name}' was created but use_network_pools=true! "
                    "This means the subnet will inherit the network's private pool instead of using the specified CIDR. "
                    "This is a bug in the Nebius API - it ignored our explicit use_network_pools=False setting. "
                    "The subnet has been created incorrectly and must be deleted manually."
                )

            return subnet

        return None

    def _ensure_vpngw_subnet(
        self,
        client: CloudServices,
        spec: GatewayGroupSpec,
        *,
        strict: bool = False,
    ) -> str | None:
        """Ensure the configured dedicated gateway subnet exists in the chosen network."""
        if client is None:
            return None

        subnet_settings = self._gateway_subnet_settings(spec)
        subnet_name = str(subnet_settings["name"])
        desired_cidr = subnet_settings["cidr"]
        desired_prefix_length = int(subnet_settings["prefix_length"])

        try:
            desired_network = _parse_ipv4_network(desired_cidr) if desired_cidr else None
            if desired_cidr and desired_network is None:
                raise ValueError(
                    f"gateway_group.subnet.cidr must be a valid IPv4 CIDR, got {desired_cidr!r}."
                )
            if strict:
                network_obj, network_id, network_name = self._resolve_gateway_network(
                    client,
                    spec,
                    report_selection=True,
                    strict=True,
                )
            else:
                network_obj, network_id, network_name = self._resolve_gateway_network(
                    client,
                    spec,
                    report_selection=True,
                )
            if strict:
                subnet_obj = self._find_gateway_subnet(
                    client,
                    network_id,
                    subnet_name,
                    strict=True,
                )
            else:
                subnet_obj = self._find_gateway_subnet(
                    client,
                    network_id,
                    subnet_name,
                )
            if subnet_obj is not None:
                existing_network = self._validate_existing_gateway_subnet(
                    subnet_obj,
                    subnet_name,
                    desired_network,
                    desired_prefix_length,
                )
                print(
                    f"[VMManager] Found existing gateway subnet '{subnet_name}' ({existing_network})"
                )

            if subnet_obj is None:
                try:
                    print(f"[VMManager] Creating gateway subnet '{subnet_name}' ...")
                    cidr_to_use = self._select_gateway_subnet_cidr(
                        client,
                        network_obj,
                        network_id,
                        desired_network,
                        desired_prefix_length,
                        network_name,
                        strict=strict,
                    )
                    subnet_obj = self._create_gateway_subnet(
                        client,
                        subnet_name,
                        network_id,
                        cidr_to_use,
                    )
                    if strict:
                        subnet_obj = self._find_gateway_subnet(
                            client,
                            network_id,
                            subnet_name,
                            strict=True,
                        )
                        created_network = _parse_ipv4_network(cidr_to_use)
                        if created_network is None:
                            raise RuntimeError(
                                "Created gateway subnet CIDR could not be normalized"
                            )
                        if subnet_obj is None:
                            raise RuntimeError(
                                "Created gateway subnet could not be reread by exact name"
                            )
                        self._validate_existing_gateway_subnet(
                            subnet_obj,
                            subnet_name,
                            created_network,
                            desired_prefix_length,
                        )
                except Exception as e:
                    raise RuntimeError(
                        f"[VMManager] Failed to create '{subnet_name}' in {network_name}: {e}. "
                        "Please provide gateway_group.network_id with sufficient IP space or pre-create the subnet."
                    ) from e

            if strict and subnet_obj is not None:
                if subnet_obj.parent_id != (self.project_id or ""):
                    raise RuntimeError("Gateway subnet belongs to a different project.")
                if subnet_obj.network_id != network_id:
                    raise RuntimeError("Gateway subnet belongs to a different VPC network.")
            subnet_id = self._resource_id(subnet_obj)
            if strict and not subnet_id:
                raise RuntimeError(f"Gateway subnet {subnet_name!r} has no authoritative identity.")
            return subnet_id
        except Exception as e:
            if strict:
                raise
            print(f"[VMManager] Error in _ensure_vpngw_subnet: {e}")
            return None

    @staticmethod
    def _sync_preparation_operation(operation: t.Any, *, action: str) -> None:
        """Wait for one prep mutation without turning ambiguity into success."""

        try:
            wait_workstation(operation, required=False)
            if operation_outcome(operation) is not OperationOutcome.SUCCEEDED:
                raise RuntimeError(f"{action} operation reported failure")
        except OperationIdentityError:
            raise
        except Exception as error:
            raise RuntimeError(f"{action} did not complete successfully") from error

    def _strict_route_table_by_name(
        self, client: CloudServices, name: str
    ) -> ObservedRouteTable | None:
        try:
            return client.vpc.get_route_table_by_name(
                project_id=self.project_id or "", name=name, policy=WORKSTATION_EXACT_READ
            )
        except NebiusIdentityError:
            raise RuntimeError(f"Route table {name!r} returned an inexact identity") from None
        except Exception as error:
            raise RuntimeError(f"Route table {name!r} could not be classified") from error

    def _strict_route_table_by_id(
        self, client: CloudServices, route_table_id: str
    ) -> ObservedRouteTable:
        try:
            route_table = client.vpc.get_route_table(
                route_table_id=route_table_id, policy=WORKSTATION_EXACT_READ
            )
        except NebiusIdentityError:
            raise RuntimeError(
                "Attached route table changed identity during verification"
            ) from None
        except Exception as error:
            raise RuntimeError("Attached route table could not be read") from error
        if not Scope(self.project_id or "").owns(route_table):
            raise RuntimeError("Attached route table changed identity during verification")
        return route_table

    @staticmethod
    def _route_destination_cidr(route: ObservedRoute) -> str:
        return route.destination

    @staticmethod
    def _route_uses_default_egress(route: ObservedRoute) -> bool:
        return route.next_hop.default_egress_gateway

    def _list_route_table_routes(
        self, client: CloudServices, route_table_id: str
    ) -> tuple[ObservedRoute, ...]:
        return client.vpc.list_routes_in(
            route_table_id=route_table_id, list_context="Route table route"
        )

    def _route_table_attached_subnets(
        self,
        client: CloudServices,
        *,
        network_id: str,
        route_table_id: str,
    ) -> set[str]:
        subnets = client.vpc.list_subnets_on(
            network_id=network_id, list_context="Route table subnet assignment"
        )
        attached: set[str] = set()
        for subnet in subnets:
            if subnet.route_table_id == route_table_id:
                if not subnet.id:
                    raise RuntimeError("An attached subnet has no authoritative identity")
                attached.add(subnet.id)
        return attached

    def _validate_preparation_route_table(
        self,
        route_table: ObservedRouteTable,
        *,
        network_id: str,
    ) -> str:
        route_table_id = route_table.id
        table_network_id = route_table.network_id
        if not route_table_id:
            raise RuntimeError("Route table has no authoritative identity")
        if route_table.parent_id != (self.project_id or ""):
            raise RuntimeError("Route table belongs to a different project")
        if table_network_id != network_id:
            raise RuntimeError("Route table belongs to a different VPC network")
        return route_table_id

    def _ensure_default_egress_route(
        self,
        client: CloudServices,
        route_table: ObservedRouteTable,
        *,
        network_id: str,
        subnet_id: str,
        require_exclusive_before_create: bool,
    ) -> None:
        if require_exclusive_before_create:
            attached = self._route_table_attached_subnets(
                client,
                network_id=network_id,
                route_table_id=self._resource_id(route_table) or "",
            )
            if attached != {subnet_id}:
                raise RuntimeError(
                    "The attached route table is not exclusively assigned to the gateway subnet"
                )

        routes = self._list_route_table_routes(client, self._resource_id(route_table) or "")
        default_routes = [
            route for route in routes if self._route_destination_cidr(route) == "0.0.0.0/0"
        ]
        if len(default_routes) > 1:
            raise RuntimeError("Route table has multiple default routes; refusing to choose one")
        if default_routes:
            if not self._route_uses_default_egress(default_routes[0]):
                raise RuntimeError("Route table has a conflicting 0.0.0.0/0 next hop")
            return

        for route in routes:
            if route.name == "default-egress":
                raise RuntimeError(
                    "Route name default-egress already exists with different semantics"
                )

        route_table_id = self._resource_id(route_table) or ""

        from ..nebius.network_requests import create_default_route

        request = create_default_route(route_table_id)
        try:
            operation = client.operations.submit(request)
            self._sync_preparation_operation(operation, action="Default egress route creation")
        except OperationIdentityError:
            raise
        except Exception as error:
            # The result of an accepted create may be lost. Re-list once and accept only
            # the exact postcondition, which also prevents duplicate retry creation.
            routes = self._list_route_table_routes(client, route_table_id)
            exact = [
                route
                for route in routes
                if self._route_destination_cidr(route) == "0.0.0.0/0"
                and self._route_uses_default_egress(route)
            ]
            if len(exact) != 1:
                raise RuntimeError("Default egress route creation could not be verified") from error

        verified = self._list_route_table_routes(client, route_table_id)
        exact = [
            route
            for route in verified
            if self._route_destination_cidr(route) == "0.0.0.0/0"
            and self._route_uses_default_egress(route)
        ]
        conflicting = [
            route
            for route in verified
            if self._route_destination_cidr(route) == "0.0.0.0/0"
            and not self._route_uses_default_egress(route)
        ]
        if len(exact) != 1 or conflicting:
            raise RuntimeError("Default egress route postcondition is not uniquely satisfied")

    def _reconcile_vpngw_route_table(self, client: CloudServices, subnet_id: str) -> None:

        from ..nebius.network_requests import attach_table, create_table

        try:
            subnet = client.vpc.get_subnet(
                subnet_id=subnet_id, policy=WORKSTATION_EXACT_READ, retain_source=True
            )
        except NebiusIdentityError:
            raise RuntimeError("Gateway subnet changed identity during route preparation") from None
        except Exception as error:
            raise RuntimeError(
                "Gateway subnet could not be read before route preparation"
            ) from error
        network_id = subnet.network_id
        if not network_id:
            raise RuntimeError("Gateway subnet has no VPC network identity")
        attached_route_table_id = subnet.route_table_id

        if attached_route_table_id:
            attached_table = self._strict_route_table_by_id(
                client,
                attached_route_table_id,
            )
            self._validate_preparation_route_table(attached_table, network_id=network_id)
            self._ensure_default_egress_route(
                client,
                attached_table,
                network_id=network_id,
                subnet_id=subnet_id,
                require_exclusive_before_create=True,
            )
            return

        subnet_name = subnet.name or "vpngw-subnet"
        route_table_name = self._gateway_route_table_name(subnet_name)
        route_table = self._strict_route_table_by_name(client, route_table_name)
        if route_table is None:
            request = create_table(self.project_id or "", route_table_name, network_id)
            try:
                operation = client.operations.submit(request)
                self._sync_preparation_operation(operation, action="Route table creation")
            except OperationIdentityError:
                raise
            except Exception as error:
                route_table = self._strict_route_table_by_name(
                    client,
                    route_table_name,
                )
                if route_table is None:
                    raise RuntimeError("Route table creation could not be verified") from error
            if route_table is None:
                route_table = self._strict_route_table_by_name(
                    client,
                    route_table_name,
                )
        if route_table is None:
            raise RuntimeError("Canonical route table could not be resolved")
        route_table_id = self._validate_preparation_route_table(
            route_table,
            network_id=network_id,
        )
        attached = self._route_table_attached_subnets(
            client,
            network_id=network_id,
            route_table_id=route_table_id,
        )
        if attached - {subnet_id}:
            raise RuntimeError("Canonical route table is already assigned to another subnet")
        self._ensure_default_egress_route(
            client,
            route_table,
            network_id=network_id,
            subnet_id=subnet_id,
            require_exclusive_before_create=False,
        )

        update = attach_table(subnet, self.project_id or "", route_table_id)
        operation = client.operations.submit(update)
        self._sync_preparation_operation(operation, action="Route table attachment")
        try:
            verified_subnet = client.vpc.get_subnet(
                subnet_id=subnet_id, policy=WORKSTATION_EXACT_READ
            )
        except Exception as error:
            raise RuntimeError("Route table attachment could not be reread") from error
        if verified_subnet.id != subnet_id or verified_subnet.route_table_id != route_table_id:
            raise RuntimeError("Route table attachment postcondition was not satisfied")
        verified_table = self._strict_route_table_by_id(client, route_table_id)
        self._validate_preparation_route_table(verified_table, network_id=network_id)
        self._ensure_default_egress_route(
            client,
            verified_table,
            network_id=network_id,
            subnet_id=subnet_id,
            require_exclusive_before_create=True,
        )

    def _ensure_vpngw_route_table(
        self,
        client: CloudServices,
        subnet_id: str | None,
    ) -> None:
        """Converge and verify the gateway subnet's dedicated route table."""
        if not client or not subnet_id:
            raise RuntimeError("Gateway subnet identity is required for route preparation")
        self._reconcile_vpngw_route_table(client, subnet_id)

    def get_instance_ssh_target(self, instance_index: int) -> str:
        # Placeholder fallback if external IP wasn't available in plan
        return f"{instance_index}"

    def _build_cloud_init(
        self,
        ssh_key: str | None = None,
        local_prefixes: list[str] | None = None,
        *,
        vm_ha: bool = False,
        ingress: dict[str, t.Any],
    ) -> str:
        """Return a hardened cloud-init to install deps, configure security, and setup the gateway.

        This prepares a production-hardened VPN gateway with:
        - SSH hardening (key-only, no root, limited retries)
        - Fail2ban for SSH brute-force protection
        - Unattended security upgrades
        - Auditd for exec logging
        - UFW firewall (allows IPsec, SSH from management, blocks rest)
        - System hardening (sysctl, minimal packages)

        Args:
            ssh_key: Optional SSH public key to add to ubuntu user's authorized_keys
            local_prefixes: Optional list of local VPC prefixes for firewall configuration
        """
        try:
            with resources.as_file(
                resources.files("nebius_vpngw").joinpath(
                    "systemd/nebius-vpngw-agent.service"
                    if vm_ha
                    else "systemd/nebius-vpngw-ordinary-agent.service"
                )
            ) as p:
                unit_text = p.read_text(encoding="utf-8")
        except Exception:
            unit_text = textwrap.dedent(
                """
                [Unit]
                Description=Nebius VPNGW Agent
                ConditionPathExists=/etc/nebius-vpngw/config-resolved.yaml
                After=network.target

                [Service]
                Type=simple
                Environment="PYTHONUNBUFFERED=1"
                ExecStart=/usr/bin/python3 -m nebius_vpngw.agent.main
                ExecReload=/bin/kill -HUP $MAINPID
                Restart=always
                RestartSec=3
                StandardOutput=journal
                StandardError=journal

                [Install]
                WantedBy=multi-user.target
                """
            ).strip()

        indented_unit = textwrap.indent(unit_text, " " * 12)

        # Client admission already requires one exact key; preserve its YAML-sensitive comment.
        users_section = ""
        if ssh_key:
            users_section = f"users:\n  - name: ubuntu\n    ssh_authorized_keys:\n      - {json.dumps(ssh_key)}\n"

        cloud = (
            "#cloud-config\n"
            f"{users_section}"
            "package_update: true\n"
            "package_upgrade: false\n"
            "packages:\n"
            "  - charon-systemd\n"
            "  - strongswan-swanctl\n"
            "  - strongswan-pki\n"
            "  - libcharon-extra-plugins\n"
            "  - python3\n"
            "  - python3-pip\n"
            "  - python3-yaml\n"
            "  - ufw\n"
            "  - nftables\n"
            "  - fail2ban\n"
            "  - unattended-upgrades\n"
            "  - auditd\n"
            "  - iproute2\n"
            "  - curl\n"
            "  - vim\n"
            "write_files:\n"
            "  - path: /etc/systemd/system/nebius-vpngw-agent.service\n"
            '    permissions: "0644"\n'
            "    owner: root:root\n"
            "    content: |\n"
            f"{indented_unit}\n"
            "  - path: /etc/ssh/sshd_config.d/50-vpngw.conf\n"
            '    permissions: "0644"\n'
            "    owner: root:root\n"
            "    content: |\n"
            "            Port 22\n"
            "            AddressFamily any\n"
            "            ListenAddress 0.0.0.0\n"
            "            PermitRootLogin no\n"
            "            PasswordAuthentication no\n"
            "            ChallengeResponseAuthentication no\n"
            "            UsePAM yes\n"
            "            X11Forwarding no\n"
            "            AllowTcpForwarding yes\n"
            "            GatewayPorts no\n"
            "            PermitTunnel no\n"
            "            MaxAuthTries 3\n"
            "            LogLevel VERBOSE\n"
            "            AcceptEnv LANG LC_*\n"
            "            Subsystem sftp /usr/lib/openssh/sftp-server\n"
            "  - path: /etc/fail2ban/jail.d/sshd.conf\n"
            '    permissions: "0644"\n'
            "    owner: root:root\n"
            "    content: |\n"
            "            [sshd]\n"
            "            enabled = true\n"
            "            port = ssh\n"
            "            logpath = /var/log/auth.log\n"
            "            maxretry = 3\n"
            "            bantime = 3600\n"
            "            findtime = 600\n"
            "  - path: /etc/apt/apt.conf.d/50unattended-upgrades\n"
            '    permissions: "0644"\n'
            "    owner: root:root\n"
            "    content: |\n"
            "            Unattended-Upgrade::Allowed-Origins {\n"
            '              "${distro_id}:${distro_codename}-security";\n'
            "            };\n"
            '            Unattended-Upgrade::AutoFixInterruptedDpkg "true";\n'
            '            Unattended-Upgrade::MinimalSteps "true";\n'
            '            Unattended-Upgrade::Remove-Unused-Kernel-Packages "true";\n'
            '            Unattended-Upgrade::Remove-Unused-Dependencies "true";\n'
            '            Unattended-Upgrade::Automatic-Reboot "false";\n'
            '            Unattended-Upgrade::Automatic-Reboot-Time "03:00";\n'
            "  - path: /etc/audit/rules.d/50-vpngw.rules\n"
            '    permissions: "0640"\n'
            "    owner: root:root\n"
            "    content: |\n"
            "            # Audit execve for security monitoring\n"
            "            -a always,exit -F arch=b64 -S execve -k exec\n"
            "            -a always,exit -F arch=b32 -S execve -k exec\n"
            "            # Audit file modifications in sensitive directories\n"
            "            -w /etc/ipsec.conf -p wa -k ipsec_config\n"
            "            -w /etc/ipsec.secrets -p wa -k ipsec_secrets\n"
            "            -w /etc/frr/frr.conf -p wa -k frr_config\n"
            "            -w /etc/nebius-vpngw/ -p wa -k vpngw_config\n"
            "  - path: /usr/local/bin/log-restart-required.sh\n"
            '    permissions: "0755"\n'
            "    owner: root:root\n"
            "    content: |\n"
            "            #!/bin/bash\n"
            "            if [ -f /var/run/reboot-required ]; then\n"
            '              logger -t vpngw "Restart required after updates on $(hostname)"\n'
            "            fi\n"
            "  - path: /etc/systemd/system/log-restart-required.service\n"
            '    permissions: "0644"\n'
            "    owner: root:root\n"
            "    content: |\n"
            "            [Unit]\n"
            "            Description=Log when a restart is required after upgrades\n"
            "            [Service]\n"
            "            Type=oneshot\n"
            "            ExecStart=/usr/local/bin/log-restart-required.sh\n"
            "  - path: /etc/systemd/system/log-restart-required.timer\n"
            '    permissions: "0644"\n'
            "    owner: root:root\n"
            "    content: |\n"
            "            [Unit]\n"
            "            Description=Run restart-required logger hourly\n"
            "            [Timer]\n"
            "            OnBootSec=5min\n"
            "            OnUnitActiveSec=1h\n"
            "            Persistent=true\n"
            "            [Install]\n"
            "            WantedBy=timers.target\n"
            "  - path: /etc/vpngw_peer_ips\n"
            '    permissions: "0644"\n'
            "    owner: root:root\n"
            "    content: |\n"
            "            # VPN peer public IPs (one per line)\n"
            "            # This file will be populated by the agent from connection configs\n"
            "  - path: /etc/vpngw_local_prefixes\n"
            '    permissions: "0644"\n'
            "    owner: root:root\n"
            "    content: |\n"
            "            # Local VPC prefixes to allow through firewall (one per line)\n"
            "            # This file will be populated by the agent from gateway.local_prefixes\n"
        )

        # Add local prefixes if provided
        if local_prefixes:
            for prefix in local_prefixes:
                cloud += f"            {prefix}\n"

        firewall_script = _read_firewall_setup_script()
        esp4_preflight_script = _read_esp4_preflight_script()
        cloud += (
            "  - path: /usr/local/bin/setup-vpngw-firewall.sh\n"
            '    permissions: "0755"\n'
            "    owner: root:root\n"
            "    content: |\n"
            + textwrap.indent(firewall_script.rstrip() + "\n", "            ")
            + "  - path: /usr/local/bin/nebius-vpngw-esp4-preflight.sh\n"
            '    permissions: "0755"\n'
            "    owner: root:root\n"
            "    content: |\n"
            + textwrap.indent(esp4_preflight_script.rstrip() + "\n", "            ")
        )

        cloud += (
            "  - path: /etc/systemd/system/nebius-vpngw-esp4-preflight.service\n"
            '    permissions: "0644"\n'
            "    owner: root:root\n"
            "    content: |\n"
            "            [Unit]\n"
            "            Description=Nebius VPNGW ESP4 kernel module readiness preflight\n"
            "            After=local-fs.target systemd-modules-load.service\n"
            "            Before=strongswan.service frr.service nebius-vpngw-agent.service\n"
            "            \n"
            "            [Service]\n"
            "            Type=oneshot\n"
            "            ExecStart=/usr/local/bin/nebius-vpngw-esp4-preflight.sh --verify\n"
            "            RemainAfterExit=yes\n"
            "            \n"
            "            [Install]\n"
            "            WantedBy=multi-user.target\n"
            "  - path: /etc/nebius-vpngw/frr-daemons.bootstrap\n"
            '    permissions: "0644"\n'
            "    owner: root:root\n"
            "    content: |\n"
            "            # FRR daemons configuration - enable bgpd\n"
            "            bgpd=yes\n"
            '            bgpd_options="   -A 0.0.0.0"\n'
            "            ospfd=no\n"
            "            ospf6d=no\n"
            "            ripd=no\n"
            "            ripngd=no\n"
            "            isisd=no\n"
            "            pimd=no\n"
            "            ldpd=no\n"
            "            nhrpd=no\n"
            "            eigrpd=no\n"
            "            babeld=no\n"
            "            sharpd=no\n"
            "            pbrd=no\n"
            "            bfdd=no\n"
            "            fabricd=no\n"
            "            vrrpd=no\n"
            "  - path: /etc/sysctl.d/99-zzz-vpngw.conf\n"
            '    permissions: "0644"\n'
            "    owner: root:root\n"
            "    content: |\n"
            "            ########################################\n"
            "            # Nebius VPN Gateway – XFRM Routing Stack\n"
            "            ########################################\n"
            "            \n"
            "            # 1. Boot fenced; the agent enables protected forwarding\n"
            "            net.ipv4.ip_forward = 0\n"
            "            \n"
            "            # 1.1 TCP MTU probing – recover when PMTUD is blocked\n"
            "            net.ipv4.tcp_mtu_probing = 1\n"
            "            \n"
            "            # 2. Reverse path filtering\n"
            "            # Route-based IPsec with xfrm-interfaces often looks asymmetric to the kernel.\n"
            "            # Strict or even loose rp_filter can drop valid tunnel traffic. Disable it.\n"
            "            net.ipv4.conf.all.rp_filter = 0\n"
            "            net.ipv4.conf.default.rp_filter = 0\n"
            "            \n"
            "            # Interface-specific – belt and suspenders\n"
            "            net.ipv4.conf.eth0.rp_filter = 0\n"
            "            net.ipv4.conf.lo.rp_filter = 0\n"
            "            \n"
            "            # 3. Disable ICMP redirects – the gateway must not rely on redirects, and\n"
            "            # cloud fabric should never try to optimize routes via redirects.\n"
            "            net.ipv4.conf.all.accept_redirects = 0\n"
            "            net.ipv4.conf.default.accept_redirects = 0\n"
            "            net.ipv4.conf.all.send_redirects = 0\n"
            "            net.ipv4.conf.default.send_redirects = 0\n"
            "            \n"
            "            # 4. Source routing – off for security and predictability\n"
            "            net.ipv4.conf.all.accept_source_route = 0\n"
            "            net.ipv4.conf.default.accept_source_route = 0\n"
            "            \n"
            "            # 5. Martian logging (optional, useful for debugging weird traffic)\n"
            "            net.ipv4.conf.all.log_martians = 1\n"
            "            net.ipv4.conf.default.log_martians = 1\n"
            "            \n"
            "            # 6. Basic IPv6 hygiene (if you are not using IPv6 in the tunnels yet)\n"
            "            net.ipv6.conf.all.accept_redirects = 0\n"
            "            net.ipv6.conf.default.accept_redirects = 0\n"
            "            net.ipv6.conf.all.accept_ra = 0\n"
            "            net.ipv6.conf.default.accept_ra = 0\n"
            "  - path: /etc/systemd/system/strongswan.service.d/override.conf\n"
            '    permissions: "0644"\n'
            "    owner: root:root\n"
            "    content: |\n"
            "            [Unit]\n"
            "            After=nebius-vpngw-esp4-preflight.service ufw.service network-online.target\n"
            "            Wants=ufw.service\n"
            "            Requires=nebius-vpngw-esp4-preflight.service\n"
            "  - path: /etc/systemd/system/frr.service.d/override.conf\n"
            '    permissions: "0644"\n'
            "    owner: root:root\n"
            "    content: |\n"
            "            [Unit]\n"
            "            After=strongswan.service\n"
            "            Wants=strongswan.service\n"
            "  - path: /etc/systemd/system/nebius-vpngw-agent.service.d/override.conf\n"
            '    permissions: "0644"\n'
            "    owner: root:root\n"
            "    content: |\n"
            "            [Unit]\n"
            "            After=strongswan.service frr.service\n"
            + ("            Wants=strongswan.service frr.service\n" if vm_ha else "")
        )

        # Add runcmd section
        cloud += (
            "runcmd:\n"
            "  - set -eu\n"
            '  - [ bash, -lc, "mkdir -p /etc/nebius-vpngw" ]\n'
            '  - [ bash, -lc, "mkdir -p /var/lib/nebius-vpngw" ]\n'
            '  - [ bash, -lc, "mkdir -p /etc/ipsec.d" ]\n'
            "  # Install FRR 10.x from official repository (fixes route installation bug in 8.4.4)\n"
            "  # Prevent package post-install scripts from starting FRR before configuration/ESP4 readiness\n"
            "  - [ systemctl, mask, frr.service ]\n"
            "  - [ curl, -fsS, https://deb.frrouting.org/frr/keys.asc, -o, /usr/share/keyrings/frrouting.asc ]\n"
            '  - [ bash, -euc, "UBUNTU_CODENAME=$(lsb_release -cs); echo \\"deb [signed-by=/usr/share/keyrings/frrouting.asc] https://deb.frrouting.org/frr $UBUNTU_CODENAME frr-stable\\" > /etc/apt/sources.list.d/frr.list" ]\n'
            "  - [ apt-get, update ]\n"
            '  - [ bash, -c, "DEBIAN_FRONTEND=noninteractive apt-get install -y frr frr-pythontools" ]\n'
            "  - [ install, -o, frr, -g, frr, -m, '0644', /etc/nebius-vpngw/frr-daemons.bootstrap, /etc/frr/daemons ]\n"
            "  - [ systemctl, unmask, frr.service ]\n"
            "  # Prepare ESP4 after Ubuntu package upgrades; defer VPN services if a reboot is required\n"
            '  - [ bash, -lc, "/usr/local/bin/nebius-vpngw-esp4-preflight.sh --prepare; rc=$?; if [ $rc -eq 75 ]; then exit 0; fi; exit $rc" ]\n'
            "  # Comment out conflicting sysctl settings in /etc/sysctl.conf (prevents our 99-zzz-vpngw.conf from being overridden)\n"
            "  - [ bash, -c, \"sed -i 's/^net.ipv4.ip_forward=.*/#&  # Overridden by 99-zzz-vpngw.conf/' /etc/sysctl.conf\" ]\n"
            "  - [ bash, -c, \"sed -i 's/^net.ipv4.conf.all.rp_filter=.*/#&  # Overridden by 99-zzz-vpngw.conf/' /etc/sysctl.conf\" ]\n"
            "  - [ bash, -c, \"sed -i 's/^net.ipv4.conf.default.rp_filter=.*/#&  # Overridden by 99-zzz-vpngw.conf/' /etc/sysctl.conf\" ]\n"
            "  # Apply all sysctl settings (99-zzz-vpngw.conf loads after 99-sysctl.conf symlink)\n"
            "  - [ sysctl, --system ]\n"
            "  # CRITICAL: Enable UFW firewall for security hardening\n"
            "  # UFW MUST be active for proper packet forwarding through XFRM tunnels\n"
            "  # Without UFW active, netfilter is not properly initialized and VPC traffic\n"
            "  # may not be correctly routed through the VPN gateway\n"
            '  - [ bash, -lc, "/usr/local/bin/setup-vpngw-firewall.sh > /var/log/vpngw-firewall-setup.log 2>&1" ]\n'
            "  # Load auditd rules\n"
            '  - [ bash, -lc, "augenrules --load || true" ]\n'
            "  # Enable and start services\n"
            "  - [ systemctl, daemon-reload ]\n"
            "  - [ systemctl, enable, auditd ]\n"
            "  - [ systemctl, enable, fail2ban ]\n"
            "  - [ systemctl, enable, log-restart-required.timer ]\n"
            "  - [ systemctl, enable, nebius-vpngw-esp4-preflight ]\n"
            "  - [ systemctl, enable, strongswan ]\n"
            "  - [ systemctl, enable, frr ]\n"
            "  - [ systemctl, enable, nebius-vpngw-agent ]\n"
            "  - [ systemctl, start, auditd ]\n"
            "  - [ systemctl, start, fail2ban ]\n"
            "  - [ systemctl, start, log-restart-required.timer ]\n"
            '  - [ bash, -lc, "if [ ! -f /var/lib/nebius-vpngw/esp4-reboot-pending ]; then systemctl start nebius-vpngw-esp4-preflight strongswan frr; fi" ]\n'
            "  # Validate SSH configuration, then activate the service model provided by the image\n"
            '  - [ bash, -lc, "set -e; install -d -o root -g root -m 0755 /run/sshd; /usr/sbin/sshd -t; systemctl reset-failed ssh.service ssh.socket 2>/dev/null || true; if systemctl is-active --quiet ssh.socket || systemctl is-enabled --quiet ssh.socket; then systemctl restart ssh.socket; else systemctl restart ssh.service; fi; ss -H -lnt sport = :22 | grep -q ." ]\n'
            "  # Reboot only after cloud-init has written files and enabled services\n"
            '  - [ bash, -lc, "if [ -f /var/lib/nebius-vpngw/esp4-reboot-pending ]; then logger -t vpngw \\"Rebooting to activate ESP4/kernel update before VPN services start\\"; shutdown -r +1 \\"Nebius VPN Gateway rebooting to activate ESP4/kernel update\\"; fi" ]\n'
            "  # Log completion\n"
            "  - [ bash, -c, \"logger -t vpngw 'Cloud-init hardening complete for VPN gateway'\" ]\n"
        )
        # Project one canonical policy into boot files. YAML serialization keeps the
        # standalone Python executable byte-identical to the selected product source.
        policy = ingress_policy.validate(ingress)
        document = yaml.safe_load(cloud)
        daemon_asset = Path(__file__).parents[1] / "systemd/nebius-vpngw-strongswan.conf"
        daemon_path = "/etc/systemd/system/strongswan.service.d/override.conf"
        for entry in document["write_files"]:
            if entry["path"] == daemon_path:
                entry["content"] = daemon_asset.read_text()
            elif entry["path"] == "/etc/systemd/system/nebius-vpngw-esp4-preflight.service":
                entry["content"] = (
                    resources.files("nebius_vpngw")
                    .joinpath("systemd/nebius-vpngw-esp4-preflight.service")
                    .read_text()
                )
        for entry in document["write_files"]:
            if entry["path"] == "/etc/vpngw_peer_ips":
                entry["content"] = "\n".join(policy["peer_ips"]) + "\n"
        for path, content, mode in (
            (str(ingress_policy.POLICY_FILE), ingress_policy.serialized(policy), "0600"),
            (str(ingress_policy.EXECUTABLE), Path(ingress_policy.__file__).read_text(), "0644"),
            (
                "/etc/systemd/system/ufw.service.d/override.conf",
                resources.files("nebius_vpngw")
                .joinpath("systemd/nebius-vpngw-ufw-ordering.conf")
                .read_text(),
                "0644",
            ),
            (
                "/etc/systemd/system/nebius-vpngw-ingress.service",
                resources.files("nebius_vpngw")
                .joinpath("systemd/nebius-vpngw-ingress.service")
                .read_text(),
                "0644",
            ),
        ):
            document["write_files"].append(
                {"path": path, "content": content, "permissions": mode, "owner": "root:root"}
            )
        if vm_ha:
            document["write_files"].append(
                {
                    "path": str(boot_policy.EXECUTABLE),
                    "content": Path(boot_policy.__file__).read_text(),
                    "permissions": "0644",
                    "owner": "root:root",
                }
            )
            # HA must reject unmanaged forwarding writers before applying sysctls.
            # The ordinary bootstrap keeps its established behavior.
            cloud = "\n".join(
                line
                for line in cloud.split("\n")
                if not ("sed -i" in line and "net.ipv4.ip_forward" in line)
            )
            cloud = cloud.replace(
                "  - [ sysctl, --system ]\n",
                f"  - [ /usr/bin/python3, {boot_policy.EXECUTABLE} ]\n  - [ sysctl, --system ]\n",
                1,
            )
        # Retain the canonical literal-block layout consumed by pinned host-key
        # enrollment. Compress only bundled programs using cloud-init's native
        # encoding; identity files and their admission anchors stay unchanged.
        bundled_programs = {
            str(boot_policy.EXECUTABLE),
            str(ingress_policy.EXECUTABLE),
            "/usr/local/bin/setup-vpngw-firewall.sh",
            "/usr/local/bin/nebius-vpngw-esp4-preflight.sh",
            "/usr/local/bin/log-restart-required.sh",
        }
        entries = "write_files:\n"
        for entry in document["write_files"]:
            if set(entry) != {"path", "content", "permissions", "owner"}:
                raise RuntimeError("Unsupported cloud-init file entry")
            entries += (
                f"  - path: {entry['path']}\n"
                f"    permissions: {json.dumps(entry['permissions'])}\n"
                f"    owner: {entry['owner']}\n"
            )
            if entry["path"] in bundled_programs:
                compressed = gzip.compress(entry["content"].encode("utf-8"), mtime=0)
                encoded = base64.b64encode(compressed).decode("ascii")
                entries += f"    encoding: gz+b64\n    content: {encoded}\n"
            else:
                entries += "    content: |\n" + textwrap.indent(
                    entry["content"].rstrip("\n") + "\n", " " * 12
                )
        start = cloud.index("write_files:\n")
        end = cloud.index("runcmd:\n")
        cloud = cloud[:start] + entries + cloud[end:]
        # Keep fail-fast shell setup first; ingress precedes UFW and first SSH push.
        return cloud.replace(
            "runcmd:\n  - set -eu\n",
            "runcmd:\n  - set -eu\n"
            "  - [ systemctl, daemon-reload ]\n"
            "  - [ systemctl, enable, --now, nebius-vpngw-ingress.service ]\n",
            1,
        )
