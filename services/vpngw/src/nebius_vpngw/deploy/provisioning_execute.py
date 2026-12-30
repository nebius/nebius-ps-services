"""Execute only the resources frozen by the ordinary provisioning owner.

The command envelope authorizes this child. It cannot create new intent, infer
creation ownership from a name, clear uncertain operations, or activate guests.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from ..apply_approval import digest
from ..nebius.mutations import request_method
from ..nebius.observations import Observed, ObservedAllocation
from ..nebius.prepared import PreparedRequest
from ..nebius.reads import metadata_text
from ..nebius.services import CloudServices
from .apply_command import CommandJournal
from .apply_plan import CommandPlan, Progress
from .provisioning_inventory import inventory, matches, narrowed, read, snapshot
from .provisioning_journal import ProvisioningJournal, requests_from_plan
from .provisioning_plan import PROVISIONING_ACTIONS, Request
from .replacement_cloud import Cloud


@dataclass(frozen=True)
class Bootstrap:
    template_sha256: str
    trust_sha256: str
    user_data: str = field(repr=False)


def _parent(command: CommandJournal, plan: dict, key: str) -> dict:
    if command._lock is None:
        raise RuntimeError("Provisioning requires the active command writer")
    current = command.snapshot()
    if current is None or current != command.state:
        raise RuntimeError("Provisioning command changed after admission")
    transaction = current["transaction"]
    approved = CommandPlan.parse(transaction["plan"])
    effect = next((item for item in approved.effects if item.key == key), None)
    if (
        effect is None
        or effect.owner != "ordinary-provisioning"
        or effect.request_sha256 != digest(plan)
        or current["bindings"].get(key) != plan
        or plan["project_id"] != command.project
        or plan["gateway_name"] != command.gateway
        or plan["artifact_sha256"] != approved.artifact_sha256
        or transaction["progress"][key] not in {Progress.STARTED.value, Progress.VERIFIED.value}
    ):
        raise RuntimeError("Provisioning differs from its approved command effect")
    return transaction


def _effects(services: CloudServices, journal, command, plan, approved_bootstrap, key):
    return resource_effects(
        services,
        journal,
        plan,
        authority=lambda: _parent(command, plan, key),
        approved_bootstrap=approved_bootstrap,
    )


def _read_created(
    services: CloudServices, kind: str, identifier: str, request: PreparedRequest, *, endpoint: bool
) -> Observed:
    """Compute needs the allocation ID. Pair binding also needs its public address."""
    for attempt in range(4):
        resource = read(services, kind, identifier)
        if not matches(resource, request):
            raise RuntimeError("Created resource differs from its approved request")
        if (
            not endpoint
            or not isinstance(resource, ObservedAllocation)
            or resource.family != "ipv4_public"
        ):
            return resource
        state = resource.state
        if state not in {"CREATING", "ALLOCATED"}:
            return resource  # Assignment policy rejects unexpected states.
        if state == "ALLOCATED" and resource.allocated_cidr:
            return resource
        if resource.assigned:
            raise RuntimeError("Pending public allocation has an unexpected assignment")
        if attempt < 3:
            time.sleep(1)
    # Preserve the settled receipt. A missing address is not predecessor drift.
    raise TimeoutError("Public allocation is not ready. Resume the approved operation.")


def resource_effects(
    services: CloudServices,
    journal,
    plan,
    *,
    authority,
    approved_bootstrap=None,
    allocation_policy=None,
):
    """Shared exact cloud receipt admission for provisioning and network preparation."""
    recipes = requests_from_plan(plan)
    parent = authority()

    def resolve(recipe: Request) -> PreparedRequest:
        value = None
        if recipe.guest is not None:
            value = approved_bootstrap(recipe.guest)
        return recipe.resolve(journal.state["bindings"], bootstrap=value)

    def restore(record: dict) -> PreparedRequest:
        recipe = next((item for item in recipes if item.key == record["label"]), None)
        if recipe is None:
            raise RuntimeError("Cloud request has no approved provisioning recipe")
        request = resolve(recipe)
        journal.stage(recipe, request)
        return request

    cloud = Cloud(
        services, journal, operation_scope=parent["execution_id"], restore_request=restore
    )

    def admit(*, uncertain: bool = False) -> None:
        authority()
        by_label = {value["label"]: value for value in cloud.records.values()}
        allocation_owners: dict[str, tuple[str, str]] = {}
        uncertain_compute = False
        for recipe in recipes:
            record = by_label.get(recipe.key)
            if recipe.type != "CreateInstanceRequest" or record is None:
                continue
            if record["status"] in {"intent", "accepted"}:
                uncertain_compute = True
            if record["status"] != "settled":
                continue
            request = resolve(recipe)
            for nic in request.facts.interfaces:
                for allocation_id in (nic.allocation_id, nic.public_allocation_id):
                    if allocation_id:
                        owner = (record["resource_id"], nic.name)
                        previous = allocation_owners.setdefault(allocation_id, owner)
                        if previous != owner:
                            raise RuntimeError("Provisioning allocation has multiple owners")

        def allocation_admission(resource: ObservedAllocation) -> bool:
            """Return whether its assignment is a projected Compute effect."""
            if allocation_policy is not None:
                return allocation_policy(resource)
            owner = allocation_owners.get(resource.id)
            state = resource.state
            assignment = resource.interface
            if owner is not None:
                if (
                    state != "ASSIGNED"
                    or assignment is None
                    or (assignment.instance_id, assignment.name) != owner
                ):
                    raise RuntimeError("Provisioned allocation has a different Compute owner")
                return True
            if uncertain and uncertain_compute:
                return True  # Only exact operation settlement is admitted next.
            if state != "ALLOCATED" or resource.assigned:
                raise RuntimeError("Provisioning allocation is not proven unassigned")
            return False

        updates = {}
        creations = []
        for recipe in recipes:
            record = by_label.get(recipe.key)
            if record is None:
                continue
            request = resolve(recipe)
            method = request_method(recipe.type)
            kind = PROVISIONING_ACTIONS[recipe.type]
            if method == "update":
                updates[request.resource_id] = (record, request)
            else:
                creations.append((kind, record, request))
                if record["status"] == "settled":
                    resource = _read_created(
                        services,
                        kind,
                        record["resource_id"],
                        request,
                        endpoint=allocation_policy is not None,
                    )
                    if kind == "allocation":
                        allocation_admission(narrowed(resource, ObservedAllocation))
        for identifier, expected in plan["observed"].items():
            resource = read(services, expected["kind"], identifier)
            update = updates.get(identifier)
            if update is not None:
                record, request = update
                if record["status"] == "settled":
                    if not matches(resource, request):
                        raise RuntimeError("Updated resource differs from its approved request")
                    continue
                if (
                    uncertain
                    and record["status"] in {"intent", "accepted"}
                    and matches(resource, request)
                ):
                    # Exact visible state permits settling the original
                    # operation; it never substitutes for its receipt.
                    continue
            actual_snapshot = snapshot(expected["kind"], resource)
            if expected["kind"] == "allocation" and allocation_admission(
                narrowed(resource, ObservedAllocation)
            ):
                actual_snapshot["status_sha256"] = expected["status_sha256"]
            if actual_snapshot != expected:
                raise RuntimeError("Provisioning predecessor changed after approval")
        for scope in plan["inventories"]:
            parent_id = scope["parent"]
            if parent_id.startswith("@"):
                binding = journal.state["bindings"].get(parent_id[1:])
                if binding is None:
                    continue  # The earlier table has not acquired a verified creation receipt.
                parent_id = binding["resource_id"]
            expected_ids = set(scope["ids"])
            unsettled = False
            for kind, record, request in creations:
                if kind != scope["kind"]:
                    continue
                resource_parent = (
                    request.facts.network_id if kind == "subnet" else request.parent_id
                )
                if resource_parent != parent_id:
                    continue
                if record["status"] == "settled":
                    expected_ids.add(record["resource_id"])
                elif record["status"] in {"intent", "accepted"}:
                    unsettled = True
            if uncertain and unsettled:
                # Only settle the exact previously dispatched request.
                # No next effect is admitted until this inventory matches.
                continue
            actual = {
                metadata_text(resource, "id")
                for resource in inventory(services, scope["kind"], parent_id)
            }
            if actual != expected_ids:
                raise RuntimeError("Provisioning inventory changed outside approved effects")

    return resolve, admit, cloud


def execute(
    services: CloudServices,
    journal: ProvisioningJournal,
    command: CommandJournal,
    plan: dict,
    *,
    bootstrap: Callable[[str], Bootstrap],
    key: str = "provisioning",
) -> dict:
    recipes = requests_from_plan(plan)
    parent = _parent(command, plan, key)

    def approved_bootstrap(guest: str) -> str:
        supplied = bootstrap(guest)
        expected = plan["bootstraps"][guest]
        if (
            supplied.template_sha256 != expected["template_sha256"]
            or supplied.trust_sha256 != expected["trust_sha256"]
            or not isinstance(supplied.user_data, str)
            or not supplied.user_data
        ):
            raise RuntimeError("Provisioning bootstrap or trust intent changed")
        return supplied.user_data

    # Reject a changed protected owner input before creating even the first
    # disk. Recheck it when resolving each exact Compute request on replay.
    for guest in plan["bootstraps"]:
        approved_bootstrap(guest)
    with journal:
        if parent["progress"][key] == Progress.VERIFIED.value and (
            not journal.state["transaction"] or journal.state["transaction"]["phase"] != "complete"
        ):
            raise RuntimeError("Completed provisioning has no terminal child receipt")
        journal.begin(plan, approval=parent["approval"], execution_id=parent["execution_id"])

        resolve, admit, cloud = _effects(services, journal, command, plan, approved_bootstrap, key)

        admit(uncertain=True)
        cloud.settle()
        admit()
        for recipe in recipes:
            request = resolve(recipe)
            journal.stage(recipe, request)
            admit()
            cloud.mutate(recipe.key, request)
            admit()
            journal.verified(recipe, request)
        admit()
        return journal.complete()


def settle_submitted(
    services: CloudServices,
    journal: ProvisioningJournal,
    command: CommandJournal,
    *,
    key: str = "provisioning",
) -> None:
    """Settle the submitted pre-Compute prefix without running its remainder.

    The coordinating caller holds all participating owner locks and separate
    settlement approval. Creation receipts remain pending until a fresh command
    explicitly reuses them; this does not fabricate completion of the old plan.
    """
    from .recovery import ReplanRejected

    if journal._lock is None:
        raise ReplanRejected("Provisioning settlement requires its active owner")
    state = journal.snapshot()
    transaction = journal.state["transaction"]
    if state != journal.state or transaction is None:
        raise ReplanRejected("Provisioning settlement lost its original child")
    plan = transaction["plan"]
    parent = _parent(command, plan, key)
    if (
        transaction["approval"] != parent["approval"]
        or transaction["execution_id"] != parent["execution_id"]
        or transaction["phase"] != "pending"
    ):
        raise ReplanRejected("Provisioning settlement has a different command owner")
    recipes = requests_from_plan(plan)
    submitted = {record["label"] for record in transaction["operations"].values()}
    if any(recipe.guest is not None and recipe.key in submitted for recipe in recipes):
        raise ReplanRejected(
            "Submitted Compute creation requires its bootstrap and guest owner",
            code="predecessor-not-settled",
        )

    def no_bootstrap(_guest):
        raise ReplanRejected("Pre-Compute settlement cannot resolve a bootstrap")

    resolve, admit, cloud = _effects(services, journal, command, plan, no_bootstrap, key)
    admit(uncertain=True)
    cloud.settle()
    admit()
    for recipe in recipes:
        if recipe.key not in submitted:
            break
        journal.verified(recipe, resolve(recipe))
    admit()
