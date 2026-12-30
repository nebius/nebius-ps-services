"""Retained-resource cloud effects and operation settlement for explicit repair."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .. import repair_guest
from .. import repair_state as storage
from ..nebius import compute_requests
from ..nebius.observations import ObservedInstance, ObservedSecurityRule
from ..nebius.operations import (
    ResourceOperations,
    partition_resource_operations,
    wait_for_settlement,
)
from ..nebius.policy import ReadPolicy
from ..nebius.security_groups import (
    create_security_group_request,
    create_security_rule_request,
    delete_security_group_request,
    delete_security_rule_request,
    deny_ipv4_egress_manifest,
    narrowed_tcp_ingress_manifest,
    security_rule_manifest_sha256,
    tcp_ingress_rule,
)
from ..nebius.services import CloudServices
from .repair_cloud_retry import RepairCloud
from .replacement_cloud import ReceiptTypeError, effect_key, resource_id
from .vm_ha_cloud import (
    VM_HA_EXACT_READ,
    InstanceCloudState,
    instance_cloud_state,
    vm_ha_request_kwargs,
    wait_vm_ha_operation,
)

# Repair receipt label families and the one request type each approves.
REPAIR_RECEIPTS = (
    ("repair-stop-", "StopInstanceRequest"),
    ("repair-start-", "StartInstanceRequest"),
    ("repair-quarantined-start-", "StartInstanceRequest"),
    ("repair-owner-attach-", "UpdateInstanceRequest"),
    ("repair-owner-detach-", "UpdateInstanceRequest"),
    ("quarantine-group-", "CreateSecurityGroupRequest"),
    ("quarantine-rule-", "CreateSecurityRuleRequest"),
    ("quarantine-attach-", "UpdateInstanceRequest"),
    ("quarantine-restore-", "UpdateInstanceRequest"),
    ("quarantine-delete-rule-", "DeleteSecurityRuleRequest"),
    ("quarantine-delete-group-", "DeleteSecurityGroupRequest"),
)


class CloudJournal:
    """Small adapter to the existing provider receipt owner, outside old state."""

    def __init__(self, root: Path, *, operation: str, intent: dict):
        self.path = root / "cloud" / operation / "operations.json"
        self.project = intent["project"]
        self.gateway = intent.get("gateway", "")
        self.targets = {target["compute"] for target in intent.get("targets", ())}
        self.operation, self.intent = operation, storage.digest(intent)
        raw = storage.read(self.path)
        self.state: dict[str, Any] = (
            json.loads(raw)
            if raw is not None
            else {
                "schema": "nebius-vpngw.repair-cloud.v1",
                "operation": operation,
                "transaction": {"approval": self.intent, "member": 0, "operations": {}},
            }
        )
        self.validate()

    def validate(self) -> None:
        transaction = self.state.get("transaction")
        if (
            set(self.state) != {"schema", "operation", "transaction"}
            or self.state["schema"] != "nebius-vpngw.repair-cloud.v1"
            or self.state["operation"] != self.operation
            or not isinstance(transaction, dict)
            or set(transaction) != {"approval", "member", "operations"}
            or transaction["approval"] != self.intent
            or transaction["member"] != 0
            or not isinstance(transaction["operations"], dict)
        ):
            raise RuntimeError("Repair cloud receipt belongs to another confirmed operation")
        records = transaction["operations"]
        groups = {
            value.get("resource_id")
            for value in records.values()
            if value.get("request_type") == "CreateSecurityGroupRequest"
            and value.get("status") == "settled"
        }
        rules = {
            value.get("resource_id")
            for value in records.values()
            if value.get("request_type") == "CreateSecurityRuleRequest"
            and value.get("status") == "settled"
        }
        for key, value in records.items():
            if value.get("request_type") not in {
                "StopInstanceRequest",
                "StartInstanceRequest",
                "UpdateInstanceRequest",
                "CreateSecurityGroupRequest",
                "DeleteSecurityGroupRequest",
                "CreateSecurityRuleRequest",
                "DeleteSecurityRuleRequest",
            } or value.get("status") not in {"intent", "accepted", "settled", "rejected", "failed"}:
                raise RuntimeError("Repair cloud receipt exceeds retained-resource scope")
            if key != effect_key(self.intent, 0, value["label"], self.operation):
                raise RuntimeError("Repair cloud receipt changed its confirmed request identity")
            request = value.get("request_metadata", {})
            kind = value["request_type"]
            metadata = request.get("metadata", {})
            if kind in {"StartInstanceRequest", "StopInstanceRequest"}:
                allowed = request.get("id") in self.targets
            elif kind == "UpdateInstanceRequest":
                allowed = metadata.get("id") in self.targets and value.get(
                    "user_data_source", metadata.get("id")
                ) == metadata.get("id")
            elif kind == "CreateSecurityGroupRequest":
                allowed = metadata.get("parent_id") == self.project and metadata.get(
                    "name", ""
                ).startswith("vpngw-repair-" + self.operation[:16] + "-")
            elif kind == "CreateSecurityRuleRequest":
                allowed = metadata.get("parent_id") in groups and metadata.get(
                    "name", ""
                ).startswith("repair-")
            elif kind == "DeleteSecurityGroupRequest":
                allowed = request.get("id") in groups
            else:
                allowed = request.get("id") in rules
            if not allowed:
                raise RuntimeError(
                    "Repair cloud request points outside retained targets or owned quarantine"
                )

    def receipt_request_type(self, key: str, record: dict) -> str:
        """The repair owner's label binding for one of its Cloud receipts.

        Each repair label family approves one request type; a confirmed retry
        keeps its base label's type. A destruction cleanup label names only a
        quarantine resource ID, so its type is the deletion of the kind this
        journal's own settled creation receipts record for that ID.
        """
        label = record["label"]
        if key != effect_key(self.intent, 0, label, self.operation):
            raise ReceiptTypeError("Repair receipt key does not bind its label")
        base = re.sub(r"-repair-retry-[0-9]+$", "", label)
        for prefix, kind in REPAIR_RECEIPTS:
            if base.startswith(prefix) and len(base) > len(prefix):
                return kind
        if base.startswith("destroy-quarantine-"):
            identifier = base.removeprefix("destroy-quarantine-")
            created = set()
            for value in self.state["transaction"]["operations"].values():
                kind = value.get("request_type")
                if (
                    value.get("status") == "settled"
                    and value.get("resource_id") == identifier
                    and kind in {"CreateSecurityGroupRequest", "CreateSecurityRuleRequest"}
                ):
                    created.add(kind)
            if created == {"CreateSecurityRuleRequest"}:
                return "DeleteSecurityRuleRequest"
            if created == {"CreateSecurityGroupRequest"}:
                return "DeleteSecurityGroupRequest"
        raise ReceiptTypeError("Repair receipt label has no approved request")

    def save(self) -> None:
        self.validate()
        storage.publish(self.path, self.state)


def retained_binding(instance: ObservedInstance) -> dict:
    """Immutable infrastructure identity; excludes mutable HA alias ownership."""
    interfaces = instance.interfaces
    result: dict[str, Any] = {
        "compute": resource_id(instance),
        "project": instance.parent_id,
        "disk": instance.boot_disk_id,
        "nics": [
            {
                "name": nic.name,
                "subnet": nic.subnet_id,
                "private": nic.primary_allocation_id,
                "public": nic.public.allocation_id if nic.public is not None else "",
            }
            for nic in sorted(interfaces, key=lambda item: item.name)
        ],
    }
    if (
        not result["compute"]
        or not result["disk"]
        or not result["project"]
        or not interfaces
        or any(nic.public is None for nic in interfaces)
        or any(not row["name"] or not row["subnet"] for row in result["nics"])
    ):
        raise RuntimeError("Repair requires complete existing VM, disk and NIC identities")
    return result


def settle_resource(
    operations: ResourceOperations, identifier: str, progress: Callable[[str], None] | None = None
) -> tuple[str, ...]:
    """Wait for every listed operation on an exact resource, including failures.

    A listed operation that already carries terminal ``status`` is settled
    evidence by the provider contract (status is set only when the operation
    completed), so only operations without terminal status are read and waited
    individually. This is not proof that a lost request never existed. The
    caller additionally excludes old writers, settles known accepted receipts,
    and proves both HA members Stopped before permitting ownership
    reconstruction.
    """
    inventory = operations.list_for_resource(
        identifier,
        page_size=500,
        context="Repair resource operations",
        request_kwargs=vm_ha_request_kwargs,
    )
    completed, pending = partition_resource_operations(inventory, identifier)
    for index, operation_id in enumerate(pending):
        if progress is not None:
            progress(
                f"{len(completed) + index} of {len(inventory)} recorded operations settled; "
                f"waiting on pending operation {index + 1} of {len(pending)}"
            )
        operation = operations.poll(
            operation_id,
            ReadPolicy(request_kwargs=vm_ha_request_kwargs),
            resource_id=identifier,
        )
        wait_for_settlement(
            operation,
            wait=wait_vm_ha_operation,
            pending_error="Old provider operation remains unsettled",
        )
        completed.append(operation_id)
    return tuple(sorted(completed))


class RetainedCloud:
    def __init__(self, services: CloudServices, journal: CloudJournal, bindings: dict[str, dict]):
        self.services, self.journal, self.bindings = services, journal, bindings
        self.owner = RepairCloud(
            services, journal, member_index=0, operation_scope=journal.operation
        )

    def require(self, name: str, *, retain_source: bool = False) -> ObservedInstance:
        expected = self.bindings[name]
        current = self.owner.get_instance(expected["compute"], retain_source=retain_source)
        if retained_binding(current) != expected:
            raise RuntimeError("Retained gateway identity changed during repair")
        return current

    def transition_label(self, prefix: str, name: str) -> str:
        """Use a fresh effect for each observed power transition.

        Start/Stop need not change the Compute spec revision. Previously
        settled operations cannot stand in for a later stop of the same VM.
        Callers settle uncertain effects before rereading current power state.
        """
        prefix += "-" + name + "-"
        prior = [
            record for record in self.owner.records.values() if record["label"].startswith(prefix)
        ]
        if any(record["status"] in {"intent", "accepted"} for record in prior):
            raise RuntimeError("Prior repair power transition is still settling")
        return prefix + str(len(prior) + 1)

    def settle(self) -> dict[str, list[str]]:

        from . import repair_progress

        self.owner.settle()
        operations = self.owner.services.operations.for_resource("CreateInstanceRequest")
        settled: dict[str, list[str]] = {}
        for name in sorted(self.bindings):
            repair_progress.waiting(
                repair_progress.Wait.SETTLING, detail=f"member {name}: reading recorded operations"
            )

            def report(message: str, member: str = name) -> None:
                repair_progress.waiting(
                    repair_progress.Wait.SETTLING, detail=f"member {member}: {message}"
                )

            identifier = self.require(name).id
            settled[name] = list(settle_resource(operations, identifier, progress=report))
        return settled

    def stop_order(self, order: Sequence[str] | None) -> list[str]:
        names = list(order) if order is not None else sorted(self.bindings)
        if sorted(names) != sorted(self.bindings):
            raise RuntimeError("Repair stop order must cover exactly the retained members")
        return names

    def stop_all(self, order: Sequence[str] | None = None) -> None:

        from . import repair_progress

        self.settle()
        for name in self.stop_order(order):
            current = self.require(name)
            if instance_cloud_state(current) is not InstanceCloudState.STOPPED:
                repair_progress.waiting(
                    repair_progress.Wait.STOPPING, detail=f"member {name}: stopping"
                )
                self.owner.mutate(
                    self.transition_label("repair-stop", name),
                    compute_requests.stop_instance(current.id),
                )
            self.owner.require_stopped(current.id)
        self.settle()
        for name in self.bindings:
            self.owner.require_stopped(self.require(name).id)

    def start_guarded(self, name: str, *, boot_protection: dict) -> None:

        if (
            boot_protection.get("operation") != self.journal.operation
            or boot_protection.get("guard") != hashlib.sha256(repair_guest.GUARD).hexdigest()
            or boot_protection.get("compute") != self.bindings[name]["compute"]
            or boot_protection.get("binding") != storage.digest(self.bindings[name])
            or not boot_protection.get("boot")
        ):
            raise RuntimeError("Repair start requires independently verified boot protection")
        self.owner.settle()
        current = self.require(name)
        if instance_cloud_state(current) is InstanceCloudState.RUNNING:
            self.owner.settle()
            return
        self.owner.require_stopped(current.id)
        self.owner.mutate(
            self.transition_label("repair-start", name),
            compute_requests.start_instance(current.id),
        )
        if instance_cloud_state(self.require(name)) is not InstanceCloudState.RUNNING:
            raise RuntimeError("Guarded repair guest has not reached Running")

    def select_owner(self, *, allocation_id: str, name: str, nic_name: str) -> None:

        from .vm_ha_cloud import (
            AllocationOwner,
            allocation_observation,
            network_interface_alias_allocation_ids,
        )

        self.settle()
        settle_resource(
            self.owner.services.operations.for_resource("CreateAllocationRequest"), allocation_id
        )
        for member in self.bindings:
            self.owner.require_stopped(self.require(member).id)
        expected = AllocationOwner(self.bindings[name]["compute"], nic_name)
        current_allocation = self.owner.services.vpc.get_allocation(
            allocation_id=allocation_id, policy=VM_HA_EXACT_READ
        )
        observed = allocation_observation(allocation_id, current_allocation).owner
        if observed is not None and observed.instance_id not in {
            value["compute"] for value in self.bindings.values()
        }:
            raise RuntimeError("Repair shared allocation is attached outside the retained pair")

        def change(member: str, *, present: bool) -> None:
            current = self.require(member, retain_source=True)
            self.owner.require_stopped(current.id)
            selected = [
                nic
                for nic in current.interfaces
                if (
                    nic.name == nic_name
                    if present
                    else allocation_id
                    in network_interface_alias_allocation_ids(nic, description="Repair member NIC")
                )
            ]
            for nic in selected:
                aliases = network_interface_alias_allocation_ids(
                    nic, description="Repair member NIC"
                )
                if (allocation_id in aliases) is present:
                    continue
                desired = (
                    sorted(set(aliases) | {allocation_id})
                    if present
                    else [item for item in aliases if item != allocation_id]
                )
                self.owner.mutate(
                    ("repair-owner-attach-" if present else "repair-owner-detach-")
                    + member
                    + "-"
                    + nic.name,
                    compute_requests.set_interface_aliases(current, nic.name, desired),
                )

        for member in sorted(set(self.bindings) - {name}):
            change(member, present=False)
        change(name, present=True)
        current_allocation = self.owner.services.vpc.get_allocation(
            allocation_id=allocation_id, policy=VM_HA_EXACT_READ
        )
        if allocation_observation(allocation_id, current_allocation).owner != expected:
            raise RuntimeError("Repair shared allocation ownership did not verify")


def management_rules(rules: tuple[ObservedSecurityRule, ...]) -> tuple[dict[str, Any], ...]:
    """Narrow existing stateful SSH access, retaining its deny ordering.

    Each rule must be an exact read; the result is rule manifests.
    """
    ssh_port = 22
    result = []
    has_ssh_allow = False
    for rule in rules:
        ingress = tcp_ingress_rule(rule)
        if ingress is None:
            continue
        if ingress.destination_ports and ssh_port not in ingress.destination_ports:
            continue
        if ingress.allows_access and not ingress.stateful_or_unspecified:
            # Turning a stateless allow into a stateful grant could open access
            # denied by the original egress policy. Never broaden it implicitly.
            continue
        result.append(
            narrowed_tcp_ingress_manifest(rule, port=ssh_port, force_stateful=ingress.allows_access)
        )
        has_ssh_allow = has_ssh_allow or ingress.allows_access
    if not has_ssh_allow:
        from .recovery import RepairBlocked

        raise RepairBlocked("repair-quarantine-access-unproven", ownership_established=True)
    return tuple(result)


class Quarantine:
    """All-NIC isolation before booting a stopped, unguarded retained guest.

    Only existing stateful TCP/22 ingress survives. An explicit egress deny
    blocks guest-initiated API and workload connections; provider default deny
    covers all other ingress. Nebius link-local exceptions remain separate and
    must be covered by the qualified endpoint/negative-control contract.
    """

    def __init__(self, cloud: RetainedCloud, name: str):
        self.cloud, self.name = cloud, name
        self.path = cloud.journal.path.parent / ("quarantine-" + name + ".json")

    def inspect(self) -> dict:
        from .security_groups import capture

        raw = storage.read(self.path)
        if raw is not None:
            value = json.loads(raw)
            if (
                value["binding"] != self.cloud.bindings[self.name]
                or value["operation"] != self.cloud.journal.operation
            ):
                raise RuntimeError("Repair quarantine belongs to another retained target")
            return value
        current = self.cloud.require(self.name)
        self.cloud.owner.require_stopped(current.id)
        return {
            "operation": self.cloud.journal.operation,
            "binding": self.cloud.bindings[self.name],
            "original": [asdict(nic) for nic in capture(self.cloud.owner.services, current)],
            "groups": {},
            "rules": {},
            "restored": False,
        }

    def apply(self) -> dict:
        value = self.inspect()
        if value["restored"]:
            raise RuntimeError("A retired quarantine cannot authorize another unguarded start")
        self.cloud.owner.require_stopped(self.cloud.require(self.name).id)
        storage.publish(self.path, value)
        vpc = self.cloud.owner.services.vpc
        for index, nic in enumerate(value["original"]):
            key = f"{self.name}-{index}"
            group_request = create_security_group_request(
                value["binding"]["project"],
                f"vpngw-repair-{value['operation'][:16]}-{key}",
                network_id=nic["network_id"],
            )
            identifier = self.cloud.owner.mutate("quarantine-group-" + key, group_request)
            value["groups"][nic["name"]] = identifier
            storage.publish(self.path, value)
            if nic["name"] not in value["rules"]:
                predecessor: list[ObservedSecurityRule] = []
                for group in nic["effective_ids"]:
                    predecessor.extend(
                        vpc.list_security_rules(
                            group_id=group,
                            context="Repair original security rules",
                            policy=VM_HA_EXACT_READ,
                            retain_source=True,
                        )
                    )
                selected = management_rules(tuple(predecessor))
                selected += (
                    deny_ipv4_egress_manifest(priority=1, destination_cidrs=("0.0.0.0/0",)),
                )
                # Persist exact public rule bytes before any provider request;
                # a retry never reselects from subsequently changed old groups.
                value["rules"][nic["name"]] = list(selected)
                storage.publish(self.path, value)
            for ordinal, specification in enumerate(value["rules"][nic["name"]]):
                request = create_security_rule_request(
                    identifier, f"repair-{ordinal}", manifest=specification
                )
                self.cloud.owner.mutate(f"quarantine-rule-{key}-{ordinal}", request)
        self._attach(value, restore=False)
        self.verify(value)
        return value

    def _attach(self, value: dict, *, restore: bool) -> None:
        from dataclasses import replace

        from .security_group_apply import member_request
        from .security_groups import NICSecurityGroups, capture

        self.cloud.owner.settle()
        # Both attachment directions build a revision-guarded full-spec update.
        current = self.cloud.require(self.name, retain_source=True)
        if not restore:
            self.cloud.owner.require_stopped(current.id)
        before = capture(self.cloud.owner.services, current)
        desired = tuple(
            NICSecurityGroups(
                **{
                    **nic,
                    "explicit_ids": tuple(nic["explicit_ids"]),
                    "effective_ids": tuple(nic["effective_ids"]),
                }
            )
            if restore
            else replace(
                next(item for item in before if item.name == nic["name"]),
                explicit_ids=(value["groups"][nic["name"]],),
                effective_ids=(value["groups"][nic["name"]],),
            )
            for nic in value["original"]
        )
        if before != desired:
            request = member_request(
                current,
                {
                    "compute_id": current.id,
                    "before": [asdict(item) for item in before],
                    "desired": [asdict(item) for item in desired],
                },
                self.cloud.services,
            )
            label = ("quarantine-restore-" if restore else "quarantine-attach-") + self.name
            self.cloud.owner.mutate(label, request)
        if capture(self.cloud.owner.services, self.cloud.require(self.name)) != desired:
            raise RuntimeError("Repair quarantine attachments did not match on every NIC")

    def _rules(self, group: str) -> tuple[ObservedSecurityRule, ...]:
        return self.cloud.owner.services.vpc.list_security_rules(
            group_id=group,
            context="Repair quarantine security rules",
            policy=VM_HA_EXACT_READ,
        )

    def verify(self, value: dict) -> None:
        from .security_groups import capture

        for nic in capture(self.cloud.owner.services, self.cloud.require(self.name)):
            if (
                nic.explicit_ids != (value["groups"][nic.name],)
                or nic.effective_ids != nic.explicit_ids
            ):
                raise RuntimeError("Repair quarantine has a permissive or changed attachment")

            actual = self._rules(nic.explicit_ids[0])
            expected = [security_rule_manifest_sha256(raw) for raw in value["rules"][nic.name]]
            if sorted(rule.fingerprint.spec_sha256 for rule in actual) != sorted(expected):
                raise RuntimeError("Repair quarantine policy differs from its exact rules")

    def restore(self, *, boot_protection: dict) -> None:
        value = self.inspect()
        expected = {
            "operation": self.cloud.journal.operation,
            "compute": value["binding"]["compute"],
            "binding": storage.digest(value["binding"]),
            "guard": hashlib.sha256(repair_guest.GUARD).hexdigest(),
        }
        if any(
            boot_protection.get(key) != item for key, item in expected.items()
        ) or not boot_protection.get("boot"):
            raise RuntimeError(
                "Repair quarantine release requires exact independent boot protection"
            )
        self._attach(value, restore=True)
        value["restored"] = True
        storage.publish(self.path, value)

    def start(self) -> None:

        value = self.inspect()
        if value["restored"]:
            raise RuntimeError("Restored network policy cannot authorize unguarded boot")
        self.verify(value)
        self.cloud.owner.settle()
        current = self.cloud.require(self.name)
        if instance_cloud_state(current) is InstanceCloudState.RUNNING:
            self.cloud.owner.settle()
            return
        self.cloud.owner.require_stopped(current.id)
        self.cloud.owner.mutate(
            self.cloud.transition_label("repair-quarantined-start", self.name),
            compute_requests.start_instance(current.id),
        )
        self.verify(value)

    def cleanup(self) -> None:
        value = self.inspect()
        if not value["restored"]:
            raise RuntimeError("Repair quarantine cleanup precedes attachment restoration")
        self.cloud.owner.settle()
        self._attach(value, restore=True)
        for index, nic in enumerate(value["original"]):
            key = f"{self.name}-{index}"
            manifest = value["rules"].get(nic["name"], [])
            prefix = f"quarantine-rule-{key}-"
            for record in self.cloud.owner.records.values():
                if record["label"].startswith(prefix):
                    suffix = record["label"][len(prefix) :]
                    match = re.fullmatch(r"([0-9]+)(?:-repair-retry-[0-9]+)?", suffix)
                    if match is None or int(match[1]) >= len(manifest):
                        raise RuntimeError("Repair quarantine rule effect lacks its manifest")
            for ordinal, _rule in enumerate(manifest):
                label = f"quarantine-rule-{key}-{ordinal}"
                identifier = self.cloud.owner.completed(label)
                if not identifier:
                    if any(
                        record["label"] == label
                        or record["label"].startswith(label + "-repair-retry-")
                        for record in self.cloud.owner.records.values()
                    ):
                        raise RuntimeError("Repair quarantine rule creation outcome is unproven")
                    continue  # Manifest publication preceded any create effect.
                self.cloud.owner.mutate(
                    f"quarantine-delete-rule-{key}-{ordinal}",
                    delete_security_rule_request(identifier),
                )
            identifier = self.cloud.owner.completed("quarantine-group-" + key)
            label = "quarantine-group-" + key
            if not identifier and any(
                record["label"] == label or record["label"].startswith(label + "-repair-retry-")
                for record in self.cloud.owner.records.values()
            ):
                raise RuntimeError("Repair quarantine group creation outcome is unproven")
            if value["groups"].get(nic["name"], identifier) != identifier:
                raise RuntimeError("Repair quarantine group differs from its creation receipt")
            if identifier:
                self.cloud.owner.mutate(
                    "quarantine-delete-group-" + key,
                    delete_security_group_request(identifier),
                )
