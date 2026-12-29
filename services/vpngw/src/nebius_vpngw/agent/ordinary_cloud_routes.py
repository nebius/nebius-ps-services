"""Periodic ordinary route reconciliation inside the existing gateway agent."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
import uuid
from collections.abc import Callable, Iterable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yaml

from .. import ordinary_operations as operations
from .. import ordinary_route_binding as binding
from ..apply_approval import digest
from ..deploy.operator_guest import read_file
from ..deploy.operator_keys import protected_directory
from ..deploy.ordinary_route_discovery import Discovery, bound_subnets
from ..deploy.ordinary_route_execute import execute
from ..deploy.ordinary_route_plan import inspect
from ..deploy.ordinary_route_policy import AbsenceObservations, Policy
from ..deploy.route_manager import RouteManager
from ..deploy.vm_ha_cloud import VM_HA_EXACT_READ, vm_ha_observation_budget
from ..ha_tunnel_policy import connection_policies
from ..nebius.client import CredentialsFile, NebiusClient
from ..nebius.observations import ObservedSubnet
from ..nebius.policy import ReadPolicy
from ..nebius.services import CloudServices
from ..vm_ha_credentials import credential_ids_from_payload, read_vm_ha_credential_source
from . import ordinary
from .enforced_routing import table_matches
from .local_commands import CURRENT, CommandBudget, run
from .ordinary_route_authority import ROOT, RouteAuthority
from .ordinary_selection import require_quiescent
from .vm_ha.runtime import (
    _configured_bgp_summary_sessions,
    _confirmed_down_bgp_sessions,
    _established_bgp_sessions,
)
from .vm_ha.store import atomic_write_json
from .vm_ha.tunnel_observation import NativeTunnelObserver, route_destination
from .vm_ha.tunnels import Health

PERIOD_SECONDS = 15.0
TICK_BUDGET_SECONDS = 4.0
STATUS_SCHEMA = "nebius-vpngw.ordinary-route-status.v1"


def status(
    *, config_path: Path = ordinary.CONFIG, binding_path: Path = binding.PATH, root: Path = ROOT
) -> dict:
    """Read-only, generation-bound observation; never infer workload reachability."""
    result: dict = {
        "schema": STATUS_SCHEMA,
        "cloud_routes": "unknown",
        "connectivity": "unknown",
        "reason": "unavailable",
    }
    try:
        value = binding.read(binding_path)
        if value is None:
            return {**result, "reason": "runtime-not-configured"}
        boot = operations.BOOT.read_text().strip()
        owner = RouteAuthority(root).read()
        if owner is None or owner["binding"] != value:
            return {**result, "reason": "binding-unverified"}
        if owner["writer"] != "runtime":
            return {
                **result,
                "reason": "deployment-owned"
                if owner["writer"] == "deployment"
                else "workstation-reserved",
            }
        binding.authority(value, config_path.read_bytes(), boot)
        record = read_file(root / "status.json")
        if record is None or record["mode"] != 0o600 or record["uid"] != os.geteuid():
            return result
        observed = json.loads(record["content"])
        age = time.time() - observed["observed_at"]
        if (
            observed.get("generation") != value["generation"]
            or observed.get("boot_id") != boot
            or not 0 <= age <= PERIOD_SECONDS * 2 + TICK_BUDGET_SECONDS
        ):
            return {**result, "reason": "stale-observation"}
        if observed["cloud_routes"] != "verified":
            return {**result, "reason": "observation-incomplete"}
        return {
            **result,
            "cloud_routes": "verified",
            "reason": "current-observation",
            "generation": value["generation"],
            "routes": observed["routes"],
            "observed_at": observed["observed_at"],
        }
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        return result


def _output(argv) -> str:
    result = run(argv, capture_output=True, text=True, timeout=TICK_BUDGET_SECONDS)
    if result.returncode or len(result.stdout.encode()) > 1024 * 1024:
        raise RuntimeError("Ordinary route native observation is unavailable")
    return result.stdout


class _BoundManager:
    """Discovery adapter reads exact generated Compute IDs, never names alone."""

    def __init__(self, services: CloudServices, value: dict) -> None:
        self.services, self.value, self.project_id = services, value, value["project"]
        # The Compute read by the latest ``inspect_ordinary_targets``, for the
        # ``get_ha_instance`` that discovery makes right after it.
        self.inspected: tuple[str, Any] | None = None

    def _get_client(self) -> CloudServices:
        return self.services

    def _read_instance(self, identifier):
        return self.services.compute.get_instance(instance_id=identifier, policy=VM_HA_EXACT_READ)

    def get_ha_instance(self, identifier):
        # Discovery reads the gateway's Compute twice per pass: here, to prove
        # ownership, right after ``inspect_ordinary_targets`` proved its name.
        # The second use takes the first read, once; any other read is fresh.
        inspected, self.inspected = self.inspected, None
        if inspected is not None and inspected[0] == identifier:
            return inspected[1]
        return self._read_instance(identifier)

    def inspect_ordinary_targets(self, names):
        self.inspected = None
        guest = self.value["infrastructure"]["gateways"]["0"]
        if tuple(names) != (guest["name"],):
            raise RuntimeError("Ordinary runtime route node changed")
        compute = self._read_instance(guest["compute_id"])
        if compute.name != guest["name"]:
            raise RuntimeError("Ordinary runtime route Compute identity changed")
        self.inspected = (guest["compute_id"], compute)
        return {guest["name"]: (guest["compute_id"], "")}


class RuntimeDiscovery(Discovery):
    def __init__(self, services: CloudServices, value: dict, cfg: dict, journal) -> None:
        local = dict(cfg)
        local["gateway_group"] = {
            **cfg["gateway_group"],
            "network_id": value["infrastructure"]["network_id"],
            "subnet": {"name": value["gateway_subnet_name"]},
        }
        instance = SimpleNamespace(instance_index=0, hostname=value["node"])
        deployment = SimpleNamespace(iter_instance_configs=lambda: (instance,))
        super().__init__(
            _BoundManager(services, value),
            deployment,
            local,
            journal,
            RouteManager(value["project"]),
            summarize=value["policy"]["summarize"],
            # The runtime owner keeps the conversion rule it has always had: a
            # gateway bound before stage 4a with selected subnets sharing one
            # table must keep reconciling every tick (REQ-048). Only a reviewed
            # workstation apply plans a stage-4a private copy.
            isolate_tables=False,
            # A workload subnet of another project is selected only when this
            # binding names it (REQ-048): a binding published before stage 4b
            # names none, so it keeps reconciling exactly as before.
            admitted_foreign=bound_subnets(value["infrastructure"]),
        )
        self.value, self.cfg = value, cfg

    def verify_workload_owners(
        self, services: CloudServices, subnets: Iterable[ObservedSubnet], policy: ReadPolicy
    ) -> None:
        """The operator admitted these exact IDs. The gateway does not read workload IAM."""
        bound = bound_subnets(self.value["infrastructure"])
        for subnet in subnets:
            if not subnet.parent_id:
                raise RuntimeError("Runtime workload subnet has no owning project")
            if subnet.parent_id != self.value["project"] and subnet.id not in bound:
                raise RuntimeError("Cross-project workload subnet lacks an operator binding")

    def observe(self, *, completed=False) -> dict:
        self.manager.inspected = None
        try:
            result = super().observe(completed=completed)
        finally:
            self.manager.inspected = None
        if (
            result["infrastructure"] != self.value["infrastructure"]
            or digest(result["policy"].mapping()) != digest(self.value["policy"])
            or result["conversions"]
        ):
            raise RuntimeError("Ordinary runtime route infrastructure or policy changed")
        return result

    def learned(self, policy: Policy) -> dict[str, tuple[str, ...]]:
        summary = json.loads(_output(["vtysh", "-c", "show bgp summary json"]))
        expected = {
            peer
            for connection in policy.connections
            if connection.mode == "bgp"
            for peer in connection.peers
        }
        configured = _configured_bgp_summary_sessions(summary)
        known = _established_bgp_sessions(summary) | _confirmed_down_bgp_sessions(summary)
        if configured is None or not expected <= configured or not expected <= known:
            raise RuntimeError("Ordinary BGP peer evidence is incomplete")
        rib = json.loads(_output(["vtysh", "-c", "show bgp ipv4 unicast json"]))
        return {
            connection.name: self.routes.selected_peer_routes(rib, peers=set(connection.peers))
            for connection in policy.connections
            if connection.mode == "bgp"
        }

    def encrypted(self, selected: dict[str, int]) -> None:
        encrypted_routes(self.cfg, selected)


def encrypted_routes(cfg: dict, selected, *, output=None) -> None:
    """Shared read-only exact CHILD/XFRM, BGP session and kernel route proof."""
    output = output or _output
    policies = connection_policies(cfg)
    routes = json.loads(
        output(
            [
                "ip",
                "-j",
                "-4",
                "route",
                "show",
                "table",
                "all" if any(p.enforced_destinations for p in policies) else "main",
            ]
        )
    )
    observer = NativeTunnelObserver(output)
    for prefix in selected:
        owners = [p for p in policies if prefix in p.enforced_destinations]
        table = owners[0].table_for(prefix) if owners else 254
        entries = [r for r in routes if route_destination(r) == prefix and table_matches(r, table)]
        if len(entries) != 1 or entries[0].get("nexthops"):
            raise RuntimeError("Destination kernel route is ambiguous")
        entry = entries[0]
        choices = [
            (p, t)
            for p in policies
            for t in p.paths
            if t.interface == entry.get("dev")
            and (
                p.mode == "static"
                or entry.get("protocol") == "bgp"
                and entry.get("gateway") == t.peer
            )
        ]
        if len(choices) != 1:
            raise RuntimeError("Destination has no exact encrypted path")
        policy, path = choices[0]
        if (
            observer.observe(
                replace(policy, destinations=frozenset({prefix})), path.name, selected=True
            )
            is not Health.HEALTHY
        ):
            raise RuntimeError("Destination encryption is unproven")


def _observes_route(observed: dict, route_id: str) -> bool:
    """True at the first observed route with ``route_id``, in any table."""
    for rows in observed["routes"].values():
        for route in rows:
            if route.id == route_id:
                return True
    return False


class OrdinaryCloudRoutes:
    def __init__(
        self,
        *,
        config_path: Path = ordinary.CONFIG,
        binding_path: Path = binding.PATH,
        root: Path = ROOT,
        client_factory: Callable[[CredentialsFile], NebiusClient] = NebiusClient.open,
        discovery_factory=RuntimeDiscovery,
    ) -> None:
        self.config_path, self.binding_path, self.root = config_path, binding_path, root
        self.client_factory, self.discovery_factory = client_factory, discovery_factory
        self.client: NebiusClient | None = None
        self.client_identity: str | None = None
        self.absence = AbsenceObservations()

    def close(self) -> None:
        if self.client is not None:
            self.client.close()
            self.client, self.client_identity = None, None
        self.absence.unknown()

    @staticmethod
    def _credentials(value: dict) -> None:
        credentials = value["credentials"]
        payload = read_vm_ha_credential_source(Path(credentials["path"]), expected_uid=0)
        if hashlib.sha256(payload).hexdigest() != credentials[
            "sha256"
        ] or credential_ids_from_payload(payload) != (
            credentials["service_account"],
            credentials["authorized_key"],
        ):
            raise RuntimeError("Ordinary runtime route credential identity changed")

    def step(self) -> dict | None:
        try:
            return self._step()
        except Exception:
            self.absence.unknown()
            if self.root.exists():
                try:
                    protected_directory(self.root)
                    atomic_write_json(
                        self.root / "status.json",
                        {"observed_at": time.time(), "cloud_routes": "unknown"},
                    )
                except (OSError, ValueError):
                    logging.getLogger(__name__).error(
                        "Unknown route observation could not be persisted"
                    )
            raise

    def _step(self) -> dict | None:
        value = binding.read(self.binding_path)
        if value is None:
            self.close()
            return None
        with operations.mutation_lock():
            operations.require_idle()
            owner = RouteAuthority(self.root)
            current = owner.read()
            if current and current["binding"] == value and current["writer"] == "deployment":
                self.close()
                return None
            raw = self.config_path.read_bytes()
            cfg = yaml.safe_load(raw)
            if not isinstance(cfg, dict) or cfg.get("vm_ha") is not None:
                raise RuntimeError("Ordinary runtime route authority cannot operate HA")
            require_quiescent(cfg)
            boot = operations.BOOT.read_text().strip()
            identity = binding.authority(value, raw, boot)
            owner.require_runtime(value)
            self._credentials(value)
            if self.client is None or self.client_identity != identity:
                self.close()
                self.client = self.client_factory(
                    CredentialsFile(
                        value["credentials"]["path"],
                        expected_service_account_id=value["credentials"]["service_account"],
                        expected_project_id=value["project"],
                    )
                )
                self.client_identity = identity
            journal = owner.journal(value)
            discovery = self.discovery_factory(self.client, value, cfg, journal)
            token = CURRENT.set(CommandBudget(time.monotonic() + TICK_BUDGET_SECONDS))
            try:
                with vm_ha_observation_budget(seconds=TICK_BUDGET_SECONDS):
                    return self._reconcile(
                        value, raw, boot, identity, cfg, owner, journal, discovery, self.client
                    )
            except Exception:
                self.absence.unknown()
                raise
            finally:
                CURRENT.reset(token)

    def _reconcile(
        self, value, raw, boot, identity, cfg, owner, journal, discovery, services: CloudServices
    ) -> dict:
        from ..routing_semantics import require

        admission = require(runtime_binding=value)
        identity = digest([identity, admission])
        # The latest observation, with the journal's submission count when it
        # was taken. A request's admission may use it once if no submission
        # has happened since, as the executor observes after each one.
        latest: list[tuple[int, dict]] = []

        def submissions() -> int:
            state = getattr(journal, "state", None)
            transaction = state.get("transaction") if isinstance(state, dict) else None
            if not transaction:
                return 0
            return sum(
                operation.get("submission_count", 0)
                for operation in transaction["operations"].values()
            )

        def observe():
            operations.require_idle()
            owner.require_runtime(value)
            if (
                binding.read(self.binding_path) != value
                or self.config_path.read_bytes() != raw
                or operations.BOOT.read_text().strip() != boot
            ):
                raise RuntimeError("Ordinary runtime route authority changed")
            self._credentials(value)
            if require(runtime_binding=value) != admission:
                raise RuntimeError("Routing semantic admission changed during reconciliation")
            protection.verify()
            result = discovery.observe()
            latest[:] = [(submissions(), result)]
            return result

        protection = ordinary.destination_protection(cfg)
        protection.verify()
        observed = observe()
        policy = observed["policy"]
        learned = discovery.learned(policy)
        # Cloud summaries need not exist in the kernel. Prove their constituent
        # destinations and admit only BGP destinations to the dynamic ledger;
        # configured Static destinations already have their own protection.
        native_policy = replace(policy, summarize=False)
        discovery.encrypted(native_policy.select(learned))
        dynamic_policy = replace(
            native_policy, connections=tuple(c for c in policy.connections if c.mode == "bgp")
        )
        protection.admit(frozenset(dynamic_policy.select(learned)))
        admitted = frozenset(
            record["snapshot"]["destination"] for record in journal.inventory().values()
        )
        absence = self.absence.observe(identity, policy, learned, admitted)
        previous = journal.snapshot()
        pending = previous["transaction"] if previous else None
        if pending and pending["phase"] == "pending":
            plan = pending["plan"]
            if plan is None:
                raise RuntimeError("Runtime route selection is incomplete")
            # A saved cloud mutation is resumed only within its exact binding.
            if (
                plan["options"].get("runtime_binding") != digest(value)
                or plan["options"].get("routing_admission") != admission
            ):
                raise RuntimeError("Pending runtime route effect belongs to another binding")
            # An interrupted tick can publish a withdrawal plan before any
            # cloud intent. Fresh BGP evidence may invalidate that withdrawal.
            # Retain every receipt-bearing plan; only an effect-free predecessor
            # can be archived and selected again under current runtime authority.
            withdrawals = tuple(plan["requests"].values())
            if (
                not pending["operations"]
                and not pending["verified"]
                and withdrawals
                and all(
                    item["type"] == "DeleteRouteRequest" and item["reason"] == "bgp-withdrawn"
                    for item in withdrawals
                )
                and any(
                    not absence.admits(policy, learned, item["before"]["destination"])
                    for item in withdrawals
                )
            ):
                with journal:
                    observe()
                    journal.retire_unsubmitted(previous)
                pending = None
        if pending and pending["phase"] == "pending":
            approval = pending["approval"]
        else:
            plan = inspect(
                project=value["project"],
                gateway=value["gateway"],
                policy=policy,
                learned=learned,
                allocations=observed["allocations"],
                active_tables=observed["active_tables"],
                routes=observed["routes"],
                ownership=journal.inventory(),
                infrastructure=observed["infrastructure"],
                absence=absence,
            )
            plan["options"]["runtime_binding"] = digest(value)
            plan["options"]["routing_admission"] = admission
            # The same prefix can return with an identical plan after withdrawal.
            # Scope the agent's approval to one execution. RouteJournal saves it
            # before submission and the pending path above reuses it verbatim.
            approval = digest([identity, plan, uuid.uuid4().hex])
        if any(
            item["type"] not in {"CreateRouteRequest", "DeleteRouteRequest"}
            or item["type"] == "DeleteRouteRequest"
            and item["reason"] != "bgp-withdrawn"
            for item in plan["requests"].values()
        ):
            raise RuntimeError("Runtime route effects exceed generated destination authority")

        def admit_request(request):
            # Every authority check lives in ``observe``. The cloud receipt
            # owner counts a submission only after this admission, so an
            # observation made here or later, before the request is sent, is
            # never reused for the next one.
            if latest and latest[0][0] == submissions():
                observed = latest.pop()[1]
            else:
                observed = observe()
            latest.clear()
            if request.request_type == "DeleteRouteRequest":
                label, wanted = next(
                    (label, item)
                    for label, item in plan["requests"].items()
                    if item["type"] == "DeleteRouteRequest"
                    and item["request"]["id"] == request.resource_id
                )
                # A lost response can leave an already deleted route at intent.
                # Settle only its exact previously submitted idempotent request;
                # renewed BGP eligibility must not strand the old receipt. The
                # next tick can then publish the newly learned destination.
                if (
                    pending
                    and any(
                        operation["label"] == label
                        and operation["status"] == "intent"
                        and operation.get("request_type") == "DeleteRouteRequest"
                        and operation.get("submission_count", 0) > 0
                        and operation["request_sha256"] == request.sha256
                        for operation in pending["operations"].values()
                    )
                    and not _observes_route(observed, request.resource_id)
                ):
                    return
                try:
                    current = discovery.learned(policy)
                    if not absence.admits(policy, current, wanted["before"]["destination"]):
                        raise RuntimeError(
                            "Runtime withdrawal no longer has three complete absence observations"
                        )
                except Exception:
                    self.absence.unknown()
                    raise

        execute(
            services,
            journal,
            plan,
            approval=approval,
            observe=observe,
            admit_request=admit_request,
        )
        status = {
            "generation": value["generation"],
            "boot_id": boot,
            "observed_at": time.time(),
            "routes": len(journal.inventory()),
            "connectivity": "unknown",
            "cloud_routes": "verified",
        }
        atomic_write_json(self.root / "status.json", status)
        return status
