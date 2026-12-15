"""Bounded canonical identities for the physical reservation kernel."""

from __future__ import annotations

import hashlib
import re
from typing import Any

from ai_support._bounded_json import bounded_canonical_json
from ai_support.contracts import ContractRegistry, canonical_json

CAPACITY_CLASSES = {
    "node": {
        "cpu_millicores",
        "memory_bytes",
        "processes",
        "active_agents",
        "workspaces",
        "runtime_pods",
    },
    "volume": {"scratch_bytes", "persistent_bytes", "storage_inodes", "output_bytes"},
    "provider": {"model_requests", "output_bytes"},
}
MAX_QUANTITY = 9007199254740991


def identity(*parts: str) -> str:
    if any(type(part) is not str or not 1 <= len(part) <= 512 or "\x00" in part for part in parts):
        raise ValueError("Invalid resource identity")
    return hashlib.sha256(canonical_json(list(parts))).hexdigest()


def physical_pool_id(kind: str, platform_uid: str, resource_uid: str, resource_class: str) -> str:
    if kind not in CAPACITY_CLASSES or resource_class not in CAPACITY_CLASSES[kind]:
        raise ValueError("Unsupported physical capacity join")
    return identity(kind, platform_uid, resource_uid, resource_class)


def allocation_id(pool_id: str, tenant_id: str, project_id: str) -> str:
    return "pa:" + identity(pool_id, tenant_id, project_id)


def reservation_id(pool_id: str, tenant_id: str, project_id: str, operation_id: str) -> str:
    return "rr:" + identity(pool_id, tenant_id, project_id, operation_id)


def request_bytes(request: dict[str, Any]) -> bytes:
    """Validate identity and initial state, never authenticate its predecessor."""
    if not isinstance(request, dict) or set(request) != {"operation_id", "reservations"}:
        raise ValueError("Invalid reservation request")
    identity(request["operation_id"])
    items = request["reservations"]
    if not isinstance(items, list) or not 1 <= len(items) <= 64:
        raise ValueError("Invalid reservation vector")
    contracts = ContractRegistry()
    pools: set[str] = set()
    common = None
    for item in items:
        if not isinstance(item, dict) or set(item) != {"pool_id", "record"}:
            raise ValueError("Invalid reservation dimension")
        pool = item["pool_id"]
        if not isinstance(pool, str) or re.fullmatch("[a-f0-9]{64}", pool) is None or pool in pools:
            raise ValueError("Duplicate or invalid physical pool")
        pools.add(pool)
        row = contracts.validate("RunResourceReservation", item["record"])
        binding = row["binding"]
        for field in ("objective_revision", "execution_epoch", "project_authorization_revision"):
            if type(binding[field]) is not int or binding[field] > MAX_QUANTITY:
                raise ValueError("Invalid binding integer")
        if binding["generation"] is not None and type(binding["generation"]) is not int:
            raise ValueError("Invalid binding generation")
        for field in ("reserved", "consumed", "uncertain", "lease_epoch", "resource_generation"):
            if type(row[field]) is not int or row[field] > MAX_QUANTITY:
                raise ValueError("Invalid resource quantity")
        if (
            row["reserved"] <= 0
            or row["consumed"] != 0
            or row["uncertain"] != 0
            or row["state"] != "reserved"
            or row["run_id"] != binding["run_id"]
            or row["resource_class"] == "cost_microunits"
            or row["release_reason"] is not None
            or row["release_receipt_id"] is not None
            or row["reservation_id"]
            != reservation_id(
                pool,
                binding["tenant_id"],
                binding["application_project_id"],
                request["operation_id"],
            )
        ):
            raise ValueError("Invalid initial reservation")
        parent = row["parent_reservation_id"]
        if parent.startswith("pa:"):
            if parent != allocation_id(
                pool, binding["tenant_id"], binding["application_project_id"]
            ):
                raise ValueError("Invalid reservation parent")
        elif parent == row["reservation_id"] or re.fullmatch("rr:[a-f0-9]{64}", parent) is None:
            raise ValueError("Invalid reservation parent")
        signature = {
            key: row[key]
            for key in (
                "binding",
                "run_id",
                "task_group_id",
                "lease_epoch",
                "resource_generation",
                "profile_id",
                "policy_digest",
                "creation_intent_id",
                "runtime_binding_id",
            )
        }
        if common is not None and signature != common:
            raise ValueError("Mixed reservation vector identity")
        common = signature
    return bounded_canonical_json(
        {**request, "reservations": sorted(items, key=lambda item: item["pool_id"])},
        limit=262144,
        label="Reservation vector",
    )
