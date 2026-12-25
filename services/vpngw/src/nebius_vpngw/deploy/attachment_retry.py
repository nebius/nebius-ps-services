"""Review a new request after a proven no-effect attachment rejection.

The desired command and its inhibition identity remain unchanged. This owner
cannot cancel uncertainty, replace a lock or authorize an unrelated cloud edit.
"""

from __future__ import annotations

import re
from copy import deepcopy
from typing import Any

from ..nebius import compute_requests
from ..nebius.prepared import PreparedRequest
from .apply_command import CommandJournal
from .apply_plan import Progress
from .replacement import digest
from .replacement_cloud import ReceiptTypeError, effect_key

# The schema of the attachment journal that owns these receipts.
SCHEMA = "nebius-vpngw.security-group-apply.v1"
_FIELDS = {"parent", "child", "member", "rejected_key", "request_sha256", "resource_version"}


def request_scope(transaction: dict, name: str) -> str:
    successor = transaction.get("request_successors", {}).get(name)
    return (
        digest(["attachment-request-successor", transaction["operation_id"], successor["proposal"]])
        if successor
        else transaction["operation_id"]
    )


def _positive_version(value: Any) -> bool:
    """``int(value) > 0`` as before, without carrying the recorded text into an error."""
    try:
        return int(value) > 0
    except (OverflowError, TypeError, ValueError):
        return False


def validate_operation(state: dict, key: str, record: dict) -> None:
    """One attachment receipt against its journal's plan, member and policy.

    Local evidence only, shared by the journal owner and by repair retirement:
    the key binds the label to a planned member and its request scope; the
    recorded request updates that member's Compute, named only by its
    ``metadata.id``, in the journal's project from that member's own private
    data, with exactly its desired NICs and groups. Raises ``KeyError``,
    ``TypeError`` or ``ValueError``.
    """
    transaction = state["transaction"]
    members = transaction["plan"]["members"]
    name = record["label"].removeprefix("security-groups-")
    if name not in members or record["label"] != "security-groups-" + name:
        raise ValueError("Foreign attachment operation")
    member = members[name]
    request = record["request_metadata"]
    metadata = request["metadata"]
    if (
        record["request_type"] != "UpdateInstanceRequest"
        or record["status"] not in {"intent", "accepted", "settled", "rejected", "failed"}
        or key
        != effect_key(
            transaction["approval"],
            sorted(members).index(name),
            record["label"],
            request_scope(transaction, name),
        )
        # An update names its instance only in its metadata; a second ID
        # would compete with it as the operation's target.
        or "id" in request
        or metadata["id"] != member["compute_id"]
        or metadata["parent_id"] != state["project_id"]
        or not _positive_version(metadata["resource_version"])
        or re.fullmatch(r"[a-f0-9]{64}", record["request_sha256"]) is None
        or record.get("user_data_source", member["compute_id"]) != member["compute_id"]
        or (
            record["status"] in {"accepted", "settled", "failed"}
            and not record["cloud_operation_id"]
        )
        or (
            record["status"] in {"failed", "rejected"}
            and (
                set(record.get("failure", {})) != {"kind", "code"}
                or record["failure"]["kind"]
                != ("operation" if record["status"] == "failed" else "request")
                or not isinstance(record["failure"]["code"], str)
                or not record["failure"]["code"]
            )
        )
    ):
        raise ValueError("Attachment operation authority changed")
    requested = sorted(request["spec"]["network_interfaces"], key=lambda nic: nic["name"])
    wanted = member["desired"]
    if len(requested) != len(wanted) or any(
        nic["name"] != target["name"]
        or nic["subnet_id"] != target["subnet_id"]
        or sorted(group["id"] for group in nic.get("security_groups", [])) != target["explicit_ids"]
        for nic, target in zip(requested, wanted, strict=True)
    ):
        raise ValueError("Attachment operation no longer matches its desired policy")


def receipt_type(state: dict, key: str, record: dict) -> str:
    """Each attachment receipt updates one planned member's Compute groups.

    ``state`` is the whole journal envelope: the request's parent is its project.
    """
    try:
        validate_operation(state, key, record)
    except (KeyError, TypeError, ValueError) as error:
        raise ReceiptTypeError("Attachment receipt does not bind a planned member") from error
    return "UpdateInstanceRequest"


def validate_successors(transaction: dict) -> None:
    successors = transaction.get("request_successors", {})
    if not isinstance(successors, dict):
        raise ValueError("Invalid attachment request successor inventory")
    for name, successor in successors.items():
        proposal = successor["proposal"]
        if (
            name not in transaction["plan"]["members"]
            or set(successor) != {"proposal", "history"}
            or set(proposal) != _FIELDS
            or proposal["member"] != name
            or not isinstance(proposal["resource_version"], str)
            or not proposal["resource_version"].isdecimal()
            or int(proposal["resource_version"]) <= 0
            or any(
                not isinstance(value, str)
                or len(value) != 64
                or any(char not in "0123456789abcdef" for char in value)
                for value in [
                    successor["history"],
                    *(proposal[key] for key in _FIELDS - {"member", "resource_version"}),
                ]
            )
            or proposal["rejected_key"] in transaction["operations"]
        ):
            raise ValueError("Invalid reviewed attachment request successor")


def plan(manager: Any, parent: CommandJournal, transaction: dict | None) -> dict | None:
    """Read-only proposal: original authority, full request parity, fresh revision."""
    from . import security_group_apply as attachments

    if transaction is None or transaction["phase"] != "pending":
        return None
    rejected = [
        (key, item)
        for key, item in transaction["operations"].items()
        if item["status"] == "rejected"
    ]
    if not rejected:
        return None
    snapshot = parent.snapshot()
    command = snapshot["transaction"] if snapshot else None
    if (
        len(rejected) != 1
        or command is None
        or command["phase"] != "pending"
        or command["execution_id"] != transaction["operation_id"]
        or command["progress"].get("attachments") != Progress.STARTED.value
        or any(
            value != Progress.VERIFIED.value
            for key, value in command["progress"].items()
            if key != "attachments"
        )
    ):
        raise RuntimeError(
            "Rejected attachments lack their original completed command prerequisites"
        )
    key, record = rejected[0]
    if (
        type(record.get("submission_count")) is not int
        or record.get("submission_count") != 1
        or record.get("single_attempt") is not True
        or record.get("cloud_operation_id") is not None
        or record.get("failure", {}).get("kind") != "request"
        or record["failure"]["code"]
        not in {
            "ABORTED",
            "FAILED_PRECONDITION",
            "INVALID_ARGUMENT",
            "PERMISSION_DENIED",
            "UNAUTHENTICATED",
            "NOT_FOUND",
            "ALREADY_EXISTS",
            "OUT_OF_RANGE",
            "UNIMPLEMENTED",
        }
        or any(
            item["status"] != "settled"
            for other, item in transaction["operations"].items()
            if other != key
        )
    ):
        raise RuntimeError(
            "Cloud rejection does not prove no effects; retain original recovery authority"
        )
    name = record["label"].removeprefix("security-groups-")
    member = transaction["plan"]["members"][name]
    attachments.require_plan(manager, transaction["plan"], allow_desired=True)
    instance = manager.get_ha_instance(member["compute_id"], retain_source=True)
    request = attachments.member_request(instance, member, manager._get_client())
    continuity = transaction.get("owner_continuity")
    if continuity is not None and continuity["compute_id"] == member["compute_id"]:
        if not (
            str(instance.resource_version) == continuity["before_revision"]
            and instance.fingerprint.spec_sha256 == continuity["before_spec"]
            and request.facts.spec_sha256 == continuity["after_spec"]
        ):
            raise RuntimeError(
                "HA attachment owner no longer matches its prepared revision and spec; "
                "retain the command, guest inhibition and continuity receipts for guarded recovery"
            )
    signature = request.sha256
    previous = compute_requests.at_revision(
        request, int(record["request_metadata"]["metadata"]["resource_version"])
    )
    if previous.sha256 != record["request_sha256"]:
        raise RuntimeError("Unrelated Compute state changed since the rejected request")
    return {
        "parent": digest(snapshot),
        "child": digest(transaction),
        "member": name,
        "rejected_key": key,
        "request_sha256": signature,
        "resource_version": str(request.facts.resource_version),
    }


def authorize(manager: Any, parent: CommandJournal, journal: Any, proposal: dict) -> None:
    """Caller holds writer locks and has just reproven guest/HA quiescence."""
    transaction = journal.state["transaction"]
    if plan(manager, parent, transaction) != proposal:
        raise RuntimeError("Reviewed attachment request successor changed before admission")
    history = journal.archive()
    candidate = deepcopy(transaction)
    candidate["operations"].pop(proposal["rejected_key"])
    candidate.setdefault("request_successors", {})[proposal["member"]] = {
        "proposal": deepcopy(proposal),
        "history": history,
    }
    journal.state["transaction"] = candidate
    journal.save()


def require_request(transaction: dict, name: str, request: PreparedRequest) -> None:
    successor = transaction.get("request_successors", {}).get(name)
    if successor and request.sha256 != successor["proposal"]["request_sha256"]:
        raise RuntimeError("Reviewed attachment request changed; retain its successor checkpoint")
