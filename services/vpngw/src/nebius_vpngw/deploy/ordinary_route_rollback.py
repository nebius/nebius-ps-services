"""Restore one verified ordinary route-table attachment using the typed client."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from ..apply_approval import digest
from ..nebius.client import CliProfile, NebiusClient
from ..nebius.network_requests import at_subnet_revision
from ..nebius.observations import ObservedSubnet
from ..nebius.operations import (
    OperationOutcome,
    operation_outcome,
    wait_for_terminal_outcome,
    wait_workstation,
)
from ..nebius.prepared import PreparedRequest, restore_summary, review
from .apply_command import CommandJournal
from .operator_guest import read_file
from .ordinary_route_conversion import readback_matches, resolve
from .ordinary_route_ownership import RouteJournal
from .vm_ha_lifecycle import VMHAApplyLock

SCHEMA = "nebius-vpngw.route-table-rollback.v1"


def rollback_request(record: dict, transaction: dict, observed: ObservedSubnet) -> PreparedRequest:
    plan, operations = transaction["plan"], transaction["operations"]
    cutover = resolve(record, plan, operations)
    if observed.id != cutover.resource_id or not readback_matches(observed, cutover):
        raise RuntimeError("Subnet changed since the verified route-table cutover")
    original = resolve(dict(record, table_source=None), plan, {})
    rollback = at_subnet_revision(original, observed)
    facts = rollback.facts
    if (
        not facts.resource_id
        or not facts.parent_id
        or not facts.name
        or facts.resource_version <= 0
    ):
        raise RuntimeError("Rollback requires an exact subnet identity and positive revision")
    return rollback


def document(request: PreparedRequest) -> dict[str, Any]:
    """Retain the legacy JSON request when it is exact; otherwise mark it as a review."""
    fields = review(request)
    if restore_summary(request.request_type, fields).sha256 == request.sha256:
        return fields
    return {"schema": SCHEMA, "sha256": request.sha256, "request": fields}


def _load(path: Path) -> tuple[dict, str, str]:
    source = read_file(path.absolute())
    if source is None or source["uid"] != os.getuid() or source["mode"] != 0o600:
        raise ValueError("Rollback requires a private operator-owned JSON file")
    try:
        data = json.loads(source["content"])
        if not isinstance(data, dict) or data.get("schema") not in (None, SCHEMA):
            raise ValueError
        fields = data["request"] if data.get("schema") == SCHEMA else data
        identifier = fields["metadata"]["id"]
        if not isinstance(identifier, str) or not identifier:
            raise ValueError
        resource_version = fields["metadata"]["resource_version"]
        if not isinstance(resource_version, str) or not resource_version.isdecimal():
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError("Invalid route-table rollback JSON") from None
    return data, identifier, resource_version


def restore(path: Path, *, project: str, gateway: str) -> str:
    """Reconstruct one subnet update from the completed journal and verify settlement."""
    if any(part in {"", ".", ".."} or Path(part).name != part for part in (project, gateway)):
        raise ValueError("Rollback requires an exact project and gateway name")
    artifact, subnet_id, revision = _load(path)
    with VMHAApplyLock(project_id=project, gateway_name=gateway):
        if CommandJournal(project, gateway).pending():
            raise RuntimeError("Resolve the pending gateway command before rolling back routes")
        transaction = RouteJournal(project, gateway).transaction()
        if not transaction or transaction["phase"] != "complete":
            raise RuntimeError("Rollback requires the completed route-table swap journal")
        matches = [
            record
            for record in transaction["plan"]["requests"].values()
            if record["type"] == "UpdateSubnetRequest"
            and record.get("table_source") is not None
            and record["request"]["metadata"]["id"] == subnet_id
        ]
        if len(matches) != 1:
            raise RuntimeError("Rollback does not identify one subnet in the completed journal")
        with NebiusClient.open(CliProfile()) as client:
            current = client.vpc.get_subnet(subnet_id=subnet_id, retain_source=True)
            if str(current.resource_version) != revision:
                raise RuntimeError("Subnet revision changed since the rollback was exported")
            request = rollback_request(matches[0], transaction, current)
            if document(request) != artifact:
                raise RuntimeError("Rollback file does not match the verified route-table cutover")
            prior = request.facts.route_table_id
            if prior:
                table = client.vpc.get_route_table(route_table_id=prior)
                if table.id != prior or table.network_id != current.network_id:
                    raise RuntimeError("The original route table is no longer in the subnet's VPC")
            key = digest(["ordinary-route-table-rollback", project, gateway, request.sha256])
            operation = client.operations.submit(request, metadata=(("x-idempotency-key", key),))
            context = f"Route-table rollback operation {operation.id}"
            wait_for_terminal_outcome(operation, wait=wait_workstation, context=context)
            if (
                operation_outcome(operation, resource_id=subnet_id)
                is not OperationOutcome.SUCCEEDED
            ):
                raise RuntimeError(f"{context} did not succeed")
            restored = client.vpc.get_subnet(subnet_id=subnet_id)
            if (
                restored.id != subnet_id
                or not readback_matches(restored, request)
                or restored.resource_version <= current.resource_version
                or (prior and restored.attached_route_table_id != prior)
                or (not prior and not restored.attached_route_table_default)
            ):
                raise RuntimeError(f"{context} settled but the restored attachment is unverified")
    return subnet_id
