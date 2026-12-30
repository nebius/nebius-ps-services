"""Export and restore verified ordinary route-table attachments."""

from __future__ import annotations

import json
import os
import re
import shlex
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from ..apply_approval import digest
from ..apply_lock import encode
from ..nebius.client import CliProfile, NebiusClient
from ..nebius.errors import FailureKind, OperationUnavailable, SubmissionRejected, failure_kind
from ..nebius.identities import CloudOperationId, IdempotencyKey
from ..nebius.network_requests import at_subnet_revision
from ..nebius.observations import ObservedSubnet
from ..nebius.operations import (
    AcceptedOperation,
    OperationOutcome,
    operation_outcome,
    wait_for_terminal_outcome,
    wait_workstation,
)
from ..nebius.policy import WORKSTATION_READ
from ..nebius.prepared import PreparedRequest, restore_summary, review
from ..nebius.services import CloudServices
from .apply_command import CommandJournal
from .operator_guest import publish, read_file
from .operator_keys import protected_directory
from .ordinary_route_conversion import readback_matches, resolve
from .ordinary_route_ownership import RouteJournal
from .ordinary_route_plan import request_record
from .replacement import Journal, metadata_only
from .vm_ha_lifecycle import VMHAApplyLock

SCHEMA = "nebius-vpngw.route-table-rollback.v1"


def _key(project: str, gateway: str, request: PreparedRequest, attempt: int) -> IdempotencyKey:
    identity = ["ordinary-route-table-rollback", project, gateway, request.sha256]
    if attempt:
        # Keep the original key derivation for the first checkpoint and its
        # legacy pending receipts. A later explicit attempt gets its own key.
        identity.append(str(attempt))
    return IdempotencyKey(digest(identity))


class RollbackJournal(Journal):
    """One restore checkpoint alongside the route journal, which stays portable."""

    schema = "nebius-vpngw.ordinary-route-rollback-journal.v1"

    def __init__(self, routes: RouteJournal) -> None:
        super().__init__(routes.project, routes.gateway, root=routes.root / "rollback")

    def validate(self, state: dict) -> None:
        metadata_only(state)
        try:
            if (
                set(state)
                != {"schema", "project_id", "gateway_name", "revision", "bindings", "transaction"}
                or state["schema"] != self.schema
                or state["project_id"] != self.project
                or state["gateway_name"] != self.gateway
                or type(state["revision"]) is not int
                or state["revision"] < 0
                or state["bindings"] != {}
            ):
                raise ValueError
            entry = state["transaction"]
            if entry is None:
                return
            if set(entry) - {"attempt", "failure"} != {
                "cutover",
                "artifact",
                "metadata_sha256",
                "request",
                "key",
                "operation_id",
                "restored_revision",
            }:
                raise ValueError
            request = resolve(entry["request"], {}, {})
            attempt = entry.get("attempt", 0)
            if (
                entry["request"] != request_record(request)
                or request.request_type != "UpdateSubnetRequest"
                or request.facts.resource_version <= 0
                or type(attempt) is not int
                or not 0 <= attempt < state["revision"]
                or entry["key"] != _key(self.project, self.gateway, request, attempt)
                or any(
                    re.fullmatch(r"[0-9a-f]{64}", entry[field]) is None
                    for field in ("cutover", "artifact", "metadata_sha256")
                )
            ):
                raise ValueError
            if entry["operation_id"] is not None:
                CloudOperationId(entry["operation_id"])
            revision = entry["restored_revision"]
            if "failure" in entry and (
                entry["failure"] not in {"rejected", "failed", "superseded"}
                or (entry["failure"] == "rejected") != (entry["operation_id"] is None)
                or revision is not None
            ):
                raise ValueError
            if revision is not None and (
                type(revision) is not int
                or revision != request.facts.resource_version + 1
                or entry["operation_id"] is None
            ):
                raise ValueError
        except (KeyError, TypeError, ValueError, RuntimeError) as error:
            raise ValueError("Route-table rollback journal is invalid") from error

    def require_idle(self) -> None:
        state = self.snapshot()
        entry = state["transaction"] if state else None
        if entry is not None and entry["restored_revision"] is None and "failure" not in entry:
            raise RuntimeError("Resume the pending route-table rollback with its original file")


def require_no_pending_rollback(*, project: str, gateway: str) -> None:
    """Prevent another workstation writer from overlapping an interrupted restore."""
    RollbackJournal(RouteJournal(project, gateway)).require_idle()


@contextmanager
def _operator_client() -> Iterator[CloudServices]:
    """Own the CLI-profile client for standalone export and restore."""
    with NebiusClient.open(CliProfile()) as client:
        yield client


def _completed(journal: RouteJournal) -> dict:
    transaction = journal.transaction()
    if transaction is None or transaction["phase"] != "complete":
        raise RuntimeError("Rollback requires the completed route-table swap journal")
    if not transaction["plan"]["options"].get("force_copy"):
        raise RuntimeError("Rollback requires a completed explicit route-table swap")
    return transaction


def _records(transaction: dict) -> Iterator[dict]:
    for label, record in transaction["plan"]["requests"].items():
        if record["type"] == "UpdateSubnetRequest" and record.get("table_source") is not None:
            if label not in transaction["verified"]:
                raise RuntimeError("Rollback requires a verified subnet cutover")
            yield record


def _matches(
    subnet: ObservedSubnet, request: PreparedRequest, table: str, *, revision: int
) -> bool:
    facts = request.facts
    return (
        subnet.id == facts.resource_id
        and subnet.resource_version == revision
        and subnet.network_id == facts.network_id
        and not subnet.reconciling
        and readback_matches(subnet, request)
        and subnet.attached_route_table_id == table
        and (bool(facts.route_table_id) or subnet.attached_route_table_default)
    )


class _StaleCutover(RuntimeError):
    """The observed subnet no longer matches its completed cutover."""


def rollback_request(record: dict, transaction: dict, observed: ObservedSubnet) -> PreparedRequest:
    plan, operations = transaction["plan"], transaction["operations"]
    cutover = resolve(record, plan, operations)
    facts = cutover.facts
    if not _matches(observed, cutover, facts.route_table_id, revision=facts.resource_version + 1):
        raise _StaleCutover("Subnet changed since the verified route-table cutover")
    original = resolve(dict(record, table_source=None), plan, {})
    rollback = at_subnet_revision(original, observed)
    if (
        not facts.resource_id
        or not facts.parent_id
        or not facts.name
        or facts.resource_version <= 0
    ):
        raise RuntimeError("Rollback requires an exact subnet identity and positive revision")
    return rollback


def document(request: PreparedRequest) -> dict[str, Any]:
    """Retain exact legacy JSON, or bind the visible review to every typed request byte."""
    fields = review(request)
    if restore_summary(request.request_type, fields).sha256 == request.sha256:
        return fields
    return {"schema": SCHEMA, "sha256": request.sha256, "request": fields}


def export_directory(directory: Path) -> Path:
    """Preflight an operator-owned destination without following links."""
    directory = directory.absolute()
    try:
        protected_directory(directory)
        if directory.stat().st_mode & 0o700 != 0o700 or not os.access(
            directory, os.R_OK | os.W_OK | os.X_OK
        ):
            raise ValueError("must be readable, writable and searchable")
    except (OSError, ValueError) as error:
        raise ValueError(f"Rollback directory {directory} is unusable ({error})") from error
    return directory


def write_rollbacks(
    directory: Path,
    journal: RouteJournal,
    read_subnet: Callable[[str], ObservedSubnet],
    *,
    skip_stale: bool = False,
) -> tuple[Path, ...]:
    """Require every cutover on initial publication, or re-export eligible subnets."""
    transaction = _completed(journal)
    artifacts = []
    for record in _records(transaction):
        subnet_id = record["request"]["metadata"]["id"]
        observed = read_subnet(subnet_id)
        try:
            request = rollback_request(record, transaction, observed)
        except _StaleCutover:
            if not skip_stale:
                raise
            print(f"Skipping subnet {subnet_id} because it no longer matches the verified cutover.")
            continue
        artifacts.append(encode(document(request)))
    if not artifacts:
        raise _StaleCutover("Subnet changed since the verified route-table cutover")
    if _completed(journal) != transaction:
        raise RuntimeError("Route-table swap journal changed while preparing rollback guidance")
    directory = export_directory(directory)
    paths = []
    for payload in artifacts:
        path = directory / ("rollback-" + digest(payload.hex())[:32] + ".json")
        previous = read_file(path)
        desired = {
            "content": payload.decode(),
            "uid": os.getuid(),
            "gid": os.getgid(),
            "mode": 0o600,
        }
        if previous is None:
            publish(path, None, desired)
        elif any(previous[field] != desired[field] for field in ("content", "uid", "mode")):
            raise RuntimeError("Rollback artifact conflicts with exact cutover evidence")
        command = shlex.join(
            [
                "nebius-vpngw",
                "add-routes-local",
                "--rollback-file",
                str(path),
                "--project-id",
                journal.project,
                "--gateway",
                journal.gateway,
            ]
        )
        print(
            f"Verified subnet cutover. To restore its prior table while the subnet is unchanged: {command}"
        )
        paths.append(path)
    return tuple(paths)


def export_rollbacks(directory: Path, *, project: str, gateway: str) -> tuple[Path, ...]:
    """Export from a completed swap using only cloud reads and local artifact writes."""
    journal = RouteJournal(project, gateway)
    RollbackJournal(journal).require_idle()
    _require_command_idle(project, gateway)
    _completed(journal)
    directory = export_directory(directory)
    with _operator_client() as client:
        return write_rollbacks(
            directory,
            journal,
            lambda subnet_id: client.vpc.get_subnet(subnet_id=subnet_id, retain_source=True),
            skip_stale=True,
        )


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
        revision = fields["metadata"]["resource_version"]
        if not isinstance(revision, str) or not revision.isdecimal():
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError("Invalid route-table rollback JSON") from None
    return data, identifier, revision


def _require_command_idle(project: str, gateway: str) -> None:
    if CommandJournal(project, gateway).pending():
        raise RuntimeError("Resolve the pending gateway command before rolling back routes")


def _outcome(operation: AcceptedOperation, subnet_id: str) -> OperationOutcome:
    outcome = operation_outcome(operation, resource_id=subnet_id)
    if outcome is OperationOutcome.PENDING:
        wait_for_terminal_outcome(
            operation,
            wait=wait_workstation,
            context=f"Route-table rollback operation {operation.id}",
        )
        outcome = operation_outcome(operation, resource_id=subnet_id)
    return outcome


def _resume_outcome(
    client: CloudServices, request: PreparedRequest, operation_id: str
) -> OperationOutcome:
    subnet_id = request.facts.resource_id
    reference = client.operations.ref(request.request_type, operation_id)
    try:
        operation = reference.poll_once(WORKSTATION_READ)
    except OperationUnavailable as error:
        if failure_kind(error) is not FailureKind.UNSUPPORTED:
            raise
        # Some VPC deployments do not support GetOperation. The originating
        # subnet service's complete inventory must attest this exact operation.
        history = client.operations.for_resource(request.request_type).list_for_resource(
            subnet_id,
            page_size=100,
            context="Route-table rollback operation history",
            request_kwargs=WORKSTATION_READ.request_kwargs,
        )
        matches = [item for item in history if item.id == operation_id]
        if (
            len(matches) != 1
            or matches[0].resource_id != subnet_id
            or not matches[0].terminal
            or matches[0].request_sha256(request.request_type) != request.sha256
        ):
            raise RuntimeError(
                f"Route-table rollback operation {operation_id} lacks exact terminal VPC history"
            ) from error
        return (
            OperationOutcome.SUCCEEDED if matches[0].status_code == 0 else OperationOutcome.FAILED
        )
    return _outcome(operation, subnet_id)


def _restore(
    client: CloudServices,
    ledger: RollbackJournal,
    transaction: dict,
    record: dict,
    artifact: dict,
    subnet_id: str,
    revision: str,
) -> None:
    plan = transaction["plan"]
    cutover = resolve(record, plan, transaction["operations"])
    original = resolve(dict(record, table_source=None), plan, {})
    table_id = plan["conversions"][record["table_source"]]["source"]
    current = client.vpc.get_subnet(subnet_id=subnet_id, retain_source=True)
    entry = ledger.state["transaction"]
    starting = entry is None or entry["restored_revision"] is not None or "failure" in entry

    def require_original_table() -> None:
        table = client.vpc.get_route_table(route_table_id=table_id)
        if (
            table.id != table_id
            or table.network_id != current.network_id
            or (not original.facts.route_table_id and not table.default)
        ):
            raise RuntimeError("The original route table is no longer in the subnet's VPC")

    if starting:
        if str(current.resource_version) != revision:
            raise RuntimeError("Subnet revision changed since the rollback was exported")
        request = rollback_request(record, transaction, current)
        # Older plain JSON could omit immutable region. Its visible fields must
        # still match, and the submitted bytes always come from the exact read.
        expected = document(request) if artifact.get("schema") == SCHEMA else review(request)
        if expected != artifact:
            raise RuntimeError("Rollback file does not match the verified route-table cutover")
        require_original_table()
        if entry is not None:
            ledger.archive()
        attempt = ledger.state["revision"]
        entry = {
            "attempt": attempt,
            "cutover": digest(transaction),
            "artifact": digest(artifact),
            "metadata_sha256": current.fingerprint.metadata_sha256,
            "request": request_record(request),
            "key": str(_key(ledger.project, ledger.gateway, request, attempt)),
            "operation_id": None,
            "restored_revision": None,
        }
        ledger.state["transaction"] = entry
        ledger.save()
    else:
        if entry["cutover"] != digest(transaction) or entry["artifact"] != digest(artifact):
            raise RuntimeError("Resume the pending route-table rollback with its original file")
        request = resolve(entry["request"], {}, {})
        if (
            request.facts.resource_id != subnet_id
            or str(request.facts.resource_version) != revision
            or request.facts.spec_sha256 != original.facts.spec_sha256
        ):
            raise RuntimeError("Pending rollback request differs from the verified cutover")

    def restored(subnet: ObservedSubnet) -> bool:
        return subnet.fingerprint.metadata_sha256 == entry["metadata_sha256"] and _matches(
            subnet, request, table_id, revision=request.facts.resource_version + 1
        )

    def unchanged_cutover(subnet: ObservedSubnet) -> bool:
        return (
            _matches(
                subnet,
                cutover,
                cutover.facts.route_table_id,
                revision=request.facts.resource_version,
            )
            and at_subnet_revision(original, subnet).sha256 == request.sha256
        )

    def retain_failure(reason: str, subnet: ObservedSubnet) -> None:
        # Only a definitive rejection or a proven terminal operation can release
        # the writer. A later revision invalidates this CAS, never proves success.
        facts = request.facts
        if (
            subnet.id == facts.resource_id
            and subnet.parent_id == facts.parent_id
            and subnet.network_id == facts.network_id
            and not subnet.reconciling
            and subnet.resource_version > facts.resource_version
        ):
            if reason != "rejected":
                reason = "superseded"
        elif not unchanged_cutover(subnet):
            return
        entry["failure"] = reason
        ledger.save()
        ledger.archive()

    if entry["operation_id"] is None:
        at_cutover = unchanged_cutover(current)
        if not at_cutover and not restored(current):
            raise RuntimeError("Subnet changed during the pending route-table rollback")
        if at_cutover and not starting:
            require_original_table()
        # A lost acknowledgement may already have changed the subnet. Replay
        # only the frozen request and key, and require its operation evidence.
        try:
            operation = client.operations.submit(
                request, idempotency_key=IdempotencyKey(entry["key"]), retries=0
            )
        except SubmissionRejected as error:
            if starting and not error.operation_id:
                retain_failure(
                    "rejected", client.vpc.get_subnet(subnet_id=subnet_id, retain_source=True)
                )
            raise
        entry["operation_id"] = str(operation.id)
        ledger.save()
        outcome = _outcome(operation, subnet_id)
    else:
        outcome = _resume_outcome(client, request, entry["operation_id"])
    context = f"Route-table rollback operation {entry['operation_id']}"
    if outcome is OperationOutcome.FAILED:
        retain_failure("failed", client.vpc.get_subnet(subnet_id=subnet_id, retain_source=True))
    if outcome is not OperationOutcome.SUCCEEDED:
        raise RuntimeError(f"{context} did not succeed")
    after = client.vpc.get_subnet(subnet_id=subnet_id)
    if not restored(after):
        if after.resource_version > request.facts.resource_version + 1:
            retain_failure("superseded", after)
            raise RuntimeError("Subnet changed during the pending route-table rollback")
        raise RuntimeError(f"{context} settled but the restored attachment is unverified")
    entry["restored_revision"] = after.resource_version
    ledger.save()


def restore(path: Path, *, project: str, gateway: str) -> str:
    """Resume or submit one revision-bound subnet update and verify settlement."""
    journal = RouteJournal(project, gateway)
    artifact, subnet_id, revision = _load(path)
    with VMHAApplyLock(project_id=project, gateway_name=gateway):
        _require_command_idle(project, gateway)
        ledger = RollbackJournal(journal)
        with ledger:
            transaction = _completed(journal)
            matches = [
                record
                for record in _records(transaction)
                if record["request"]["metadata"]["id"] == subnet_id
            ]
            if len(matches) != 1:
                raise RuntimeError("Rollback does not identify one subnet in the completed journal")
            with _operator_client() as client:
                _restore(client, ledger, transaction, matches[0], artifact, subnet_id, revision)
    return subnet_id
