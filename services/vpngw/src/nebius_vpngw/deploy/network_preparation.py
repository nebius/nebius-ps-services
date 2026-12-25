"""Reviewed network preparation using the existing discovery and receipt owners."""

from __future__ import annotations

import uuid
from pathlib import Path

from ..apply_approval import digest
from ..nebius.allocations import create_allocation_request
from ..nebius.errors import NebiusRequestError
from ..nebius.services import CloudServices
from .provisioning_discovery import foundation
from .provisioning_execute import resource_effects
from .provisioning_inventory import read, snapshot
from .provisioning_journal import ProvisioningJournal, requests_from_plan
from .provisioning_plan import Reference, Request


class NetworkDrift(RuntimeError):
    """A reviewed predecessor changed; inspect and review the remaining effects."""


def inspect(
    manager,
    services: CloudServices,
    spec,
    *,
    configuration: str,
    artifact: str,
    profile: str | None,
) -> dict:
    network = foundation(manager, services, spec)
    requests = list(network.requests)
    observed = dict(network.observed)
    instances = manager._preparation_instance_ids(services, spec)
    endpoints = []
    used = set()
    for index in range(spec.instance_count):
        name = f"{spec.name}-{index}-eth0-ip"
        ips = manager._desired_public_ips(spec, index, 1)
        desired = ips[0] if ips else None
        attachment = (instances[index], "eth0") if instances[index] else None
        allocation, _ = manager._resolve_prepared_public_allocation(
            services,
            network.subnet,
            name,
            desired,
            {},
            strict=True,
            expected_attachment=attachment,
        )
        key = f"public:{spec.name}-{index}"
        if allocation is not None:
            allocation, _ = manager._validate_prepared_public_allocation(
                services,
                allocation,
                subnet_id=network.subnet,
                desired_ip=desired,
                expected_attachment=attachment,
            )
            identifier = allocation.id
            if identifier in used:
                raise ValueError("Pair member endpoints must be distinct")
            used.add(identifier)
            observed[identifier] = snapshot("allocation", allocation)
        else:
            requests.append(
                Request.freeze(
                    key,
                    create_allocation_request(
                        manager.project_id, name, network.subnet, public=True, cidr=desired or "/32"
                    ),
                    references=(
                        Reference("spec.ipv4_public.subnet_id", "gateway-subnet", "subnet"),
                    )
                    if network.subnet.startswith("@")
                    else (),
                )
            )
            identifier = "@" + key
        endpoints.append(
            {
                "member": index,
                "allocation": identifier,
                "attachment": list(attachment) if attachment else None,
                "address": desired,
            }
        )
    plan = {
        "project_id": manager.project_id,
        "gateway_name": spec.name,
        "configuration_sha256": configuration,
        "artifact_sha256": artifact,
        "requests": [r.mapping() for r in requests],
        "observed": observed,
        "inventories": network.inventories,
        "bootstraps": {},
    }
    requests_from_plan(plan)
    return {
        "planner": "network-preparation",
        "kind": "network",
        "plan": plan,
        "profile": profile,
        "subnet": network.subnet,
        "endpoints": endpoints,
    }


def _identifier(value: str, bindings: dict) -> str:
    return bindings[value[1:]]["resource_id"] if value.startswith("@") else value


def verify(manager, services: CloudServices, review: dict, bindings: dict) -> list[list[str]]:
    subnet = _identifier(review["subnet"], bindings)
    result = []
    for endpoint in review["endpoints"]:
        allocation = read(services, "allocation", _identifier(endpoint["allocation"], bindings))
        _, address = manager._validate_prepared_public_allocation(
            services,
            allocation,
            subnet_id=subnet,
            desired_ip=endpoint["address"],
            expected_attachment=tuple(endpoint["attachment"]) if endpoint["attachment"] else None,
        )
        result.append([address])
    if len({row[0] for row in result}) != len(result):
        raise RuntimeError("Prepared endpoint allocations are not distinct")
    return result


def execute(
    manager,
    services: CloudServices,
    review: dict,
    *,
    root: Path,
    approval: str,
    settle_only=False,
    guard=None,
) -> dict:
    """Settle original operation receipts before any retry or predecessor recheck."""
    if (
        digest(review) != approval
        or review["planner"] != "network-preparation"
        or review["kind"] != "network"
    ):
        raise ValueError("Network approval differs from the reviewed effects")
    plan = review["plan"]
    journal = ProvisioningJournal(plan["project_id"], plan["gateway_name"], root=root)
    with journal:
        previous = journal.state["transaction"]
        execution = previous["execution_id"] if previous else uuid.uuid4().hex
        journal.begin(plan, approval=approval, execution_id=execution)

        def authority():
            if guard is not None:
                guard()
            current = journal.snapshot()
            if current != journal.state or current["transaction"]["approval"] != approval:
                raise RuntimeError("Network approval changed during execution")
            return {"execution_id": execution}

        def allocation_policy(resource):
            endpoint = next(
                (
                    e
                    for e in review["endpoints"]
                    if not e["allocation"].startswith("@")
                    and e["allocation"] == resource.id
                    or e["allocation"].startswith("@")
                    and journal.state["bindings"].get(e["allocation"][1:], {}).get("resource_id")
                    == resource.id
                ),
                None,
            )
            # Before verified() stores a new binding, it must still be unassigned.
            if endpoint is None or endpoint["attachment"] is None:
                if manager._allocation_is_attached(
                    resource
                ) or not manager._allocation_has_stable_assignment_state(resource):
                    raise RuntimeError("Prepared allocation has unexpected assignment")
            else:
                manager._validate_requested_public_allocation(
                    services,
                    resource,
                    desired_ip=manager._allocation_ip_from_obj(resource),
                    alloc_name=manager._allocation_name(resource),
                    require_resolved_ip=True,
                    expected_attachment=tuple(endpoint["attachment"]),
                )
            return False

        resolve, admit, cloud = resource_effects(
            services,
            journal,
            plan,
            authority=authority,
            allocation_policy=allocation_policy,
        )

        def checked_admission(*, uncertain=False):
            try:
                admit(uncertain=uncertain)
            except RuntimeError as error:
                if isinstance(error, NebiusRequestError) and error.code is not None:
                    raise  # An unreadable predecessor is not observed drift.
                if any(r["status"] in {"intent", "accepted"} for r in cloud.records.values()):
                    raise  # Preserve ambiguous receipts; never replan over unknown effects.
                raise NetworkDrift(
                    "Network predecessors changed; review remaining effects"
                ) from error

        # Settlement is confined to already-submitted requests, never remaining effects.
        checked_admission(uncertain=True)
        cloud.settle()
        for recipe in requests_from_plan(plan):
            if any(
                r["label"] == recipe.key and r["status"] == "settled"
                for r in cloud.records.values()
            ):
                journal.verified(recipe, resolve(recipe))
        if settle_only:
            return {"settled": True}
        checked_admission()
        for recipe in requests_from_plan(plan):
            request = resolve(recipe)
            journal.stage(recipe, request)
            checked_admission()
            cloud.mutate(recipe.key, request)
            checked_admission()
            journal.verified(recipe, request)
        checked_admission()
        addresses = verify(manager, services, review, journal.state["bindings"])
        return {"receipt": journal.complete(), "addresses": addresses}
