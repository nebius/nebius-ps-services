"""Exact ordinary private allocation receipts across staged replacements."""

from __future__ import annotations

import re
from typing import Any

from .replacement import Journal, digest
from .replacement_cloud import (
    LOGICAL_LABEL,
    ROLE_LABEL,
    TRANSACTION_LABEL,
    effect_key,
    message_digest,
)
from .vm_ha_cloud import AllocationOwner, allocation_observation

HISTORY = "predecessor-primaries"
LABEL = "create-candidate-primary"


def _labels(item: dict, role: str) -> dict:
    return {
        TRANSACTION_LABEL: item["operation_id"],
        LOGICAL_LABEL: item["logical"],
        ROLE_LABEL: role,
    }


def _validate(item: dict, plan: dict) -> None:
    from .provisioning_network import create_allocation

    if (
        item["project"] != plan["project_id"]
        or item["gateway"] != plan["gateway_name"]
        or type(item["index"]) is not int
        or item["index"] < 0
        or any(
            not isinstance(value, str) or not value for key, value in item.items() if key != "index"
        )
        or not re.fullmatch("[a-f0-9]{32,64}", item["operation_id"])
        or not re.fullmatch("[a-f0-9]{64}", item["approval"])
        or item["key"] != effect_key(item["approval"], item["index"], LABEL)
        or item["source_id"] == item["compute_id"]
        or item["previous_id"] == item["allocation_id"]
        or item["proof"] != digest({k: v for k, v in item.items() if k != "proof"})
    ):
        raise ValueError("Invalid replacement primary receipt")
    request = create_allocation(item["project"], item["name"], item["subnet"], public=False)
    request.metadata.labels = _labels(item, "candidate-primary")
    if message_digest(request) != item["request_sha256"]:
        raise ValueError("Replacement primary request changed")


def history(plan: dict, items: list[dict]) -> None:
    """Every earlier candidate must be the next approved source, in order."""
    expected = plan.get("predecessor_primaries_sha256")
    if (expected is not None or items) and expected != digest(items):
        raise ValueError("Replacement primary history differs from approval")
    if not items:
        return
    if not isinstance(items, list) or plan["vm_ha"]:
        raise ValueError("Invalid replacement primary history")
    members = {m["logical_name"]: m for m in plan["members"]}
    previous: dict[str, dict] = {}
    for item in items:
        _validate(item, plan)
        name = item["logical"]
        earlier = previous.get(name)
        if earlier and (item["source_id"], item["previous_id"]) != (
            earlier["compute_id"],
            earlier["allocation_id"],
        ):
            raise ValueError("Replacement primary history is disconnected")
        previous[name] = item
    for key in ("allocation_id", "compute_id", "cloud_operation_id", "name", "key"):
        if len({i[key] for i in items}) != len(items):
            raise ValueError("Replacement primary history reuses an identity")
    for name, item in previous.items():
        member = members.get(name)
        if (
            not member
            or member["compute_id"] != item["compute_id"]
            or member["primary_allocations"] != [item["allocation_id"]]
        ):
            raise ValueError("Replacement primary history does not reach the approved member")


def require_source(state: dict | None, logical: str, instance: Any) -> None:
    operation = dict(instance.metadata.labels).get(TRANSACTION_LABEL)
    if operation:
        binding = (state or {}).get("bindings", {}).get(logical, {})
        tx = (state or {}).get("transaction") or {}
        if (
            tx.get("phase") != "complete"
            or binding.get("operation_id") != operation
            or binding.get("compute_id") != instance.metadata.id
            or tx["plan"]["operation_id"] != operation
        ):
            raise RuntimeError("Restore the exact completed predecessor bundle before replacement")


def _compute_managed(plan: dict) -> bool:
    """Identify an approved automatic primary without granting allocation authority."""
    sources = [dict(m, candidate_name="", candidate_disk_name="") for m in plan["members"]]
    return plan["operation_id"] == digest(
        [
            plan["project_id"],
            plan["desired"],
            plan["image_id"],
            plan["configuration_sha256"],
            plan["artifact_sha256"],
            sources,
            plan["routes"],
            plan.get("route_runtime"),
        ]
    )


def completed(state: dict) -> list[dict]:
    tx = state["transaction"]
    plan = tx["plan"]
    if plan["vm_ha"]:
        return []
    if tx["phase"] != "complete" or tx["approval"] != digest(plan):
        raise ValueError("Replacement primary history is not complete")
    items = list(tx["results"].get(HISTORY, []))
    history(plan, items)
    if (
        not items
        and _compute_managed(plan)
        and not any(r.get("label") == LABEL for r in tx["operations"].values())
    ):
        return []
    for index, member in enumerate(plan["members"]):
        key = effect_key(tx["approval"], index, LABEL)
        record = tx["operations"].get(key, {})
        prepared = tx["results"].get(f"{index}:prepare", {})
        active = tx["results"].get(f"{index}:activate", {})
        name = member["logical_name"]
        if (
            record.get("status") != "settled"
            or record.get("label") != LABEL
            or record.get("request_type") != "CreateAllocationRequest"
            or not record.get("cloud_operation_id")
            or not record.get("resource_id")
            or not prepared.get("compute_id")
            or not prepared.get("disk_id")
            or active.get("compute_id") != prepared["compute_id"]
            or active.get("primary_allocation_id") != record["resource_id"]
            or state["bindings"].get(name)
            != dict(
                compute_id=prepared["compute_id"],
                disk_id=prepared["disk_id"],
                operation_id=plan["operation_id"],
            )
        ):
            raise ValueError(
                "Replacement allocation lacks matching preparation and activation receipts"
            )
        (nic,) = member["desired_security_groups"]
        (source_primary,) = member["primary_allocations"]
        item = dict(
            project=plan["project_id"],
            gateway=plan["gateway_name"],
            operation_id=plan["operation_id"],
            approval=tx["approval"],
            index=index,
            logical=name,
            key=key,
            source_id=member["compute_id"],
            previous_id=source_primary,
            compute_id=prepared["compute_id"],
            disk_id=prepared["disk_id"],
            nic=nic["name"],
            subnet=nic["subnet_id"],
            name=member["candidate_name"] + "-primary",
            allocation_id=record["resource_id"],
            cloud_operation_id=record["cloud_operation_id"],
            request_sha256=record["request_sha256"],
        )
        item["proof"] = digest(item)
        _validate(item, plan)
        items.append(item)
    return items


def inventory(project: str, gateway: str) -> dict[str, dict]:
    state = Journal(project, gateway).snapshot()
    if not state or not state.get("transaction"):
        return {}
    items = completed(state)
    results: dict[str, dict] = {}
    for item in items:
        if (
            item["name"] in results
            or item["project"] != project
            or item["gateway"] != gateway
            or any(
                previous["allocation_id"] == item["allocation_id"] for previous in results.values()
            )
        ):
            raise ValueError("Replacement primary identity is ambiguous")
        results[item["name"]] = {
            **item,
            "current": item["operation_id"] == state["transaction"]["plan"]["operation_id"],
        }
    return results


def verify(item: dict, allocation: Any, instance: Any = None) -> None:
    """An old primary must be detached. Only its exact active VM can hold a current one."""
    metadata = allocation.metadata
    if (
        metadata.id != item["allocation_id"]
        or metadata.name != item["name"]
        or metadata.parent_id != item["project"]
        or dict(metadata.labels) != _labels(item, "candidate-primary")
        or not allocation.status.static
        or allocation.spec.ipv4_private is None
        or allocation.spec.ipv4_private.subnet_id != item["subnet"]
        or allocation.spec.ipv4_public is not None
    ):
        raise RuntimeError("Replacement primary allocation differs from its receipt")
    owner = allocation_observation(metadata.id, allocation).owner
    if instance is None:
        if owner is not None:
            raise RuntimeError("Replacement primary allocation is still attached")
    elif (
        not item["current"]
        or instance.metadata.name != item["logical"]
        or instance.metadata.id != item["compute_id"]
        or dict(instance.metadata.labels) != _labels(item, "active")
        or owner != AllocationOwner(item["compute_id"], item["nic"])
    ):
        raise RuntimeError("Replacement primary allocation owner changed")
