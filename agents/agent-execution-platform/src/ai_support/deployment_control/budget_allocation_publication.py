"""Finite metadata preparation; data plans never confer publication authority.

The real original-owned entry remains closed until current assembly and Domain
continuations exist. Pure plans below qualify deterministic storage mechanics,
not permission, current policies, funding, or signed budget authority.
"""

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ai_support.contracts import canonical_json

from . import budget_allocation_records as records
from .budget_allocation_authority import _require
from .configuration_inputs import digest

if TYPE_CHECKING:
    from .allocation_enrollment import _VerifiedAssembly


@dataclass(frozen=True, slots=True, repr=False)
class AllocationSnapshot:
    purpose: bytes
    registration: bytes
    head: bytes
    publications: tuple = ()
    operations: tuple = ()
    verifications: tuple = ()


@dataclass(frozen=True, slots=True, repr=False)
class AllocationPlan:
    snapshot: AllocationSnapshot
    receipt: bytes
    replay: bool


def _head(deployment, authority, revision, publication, terminal=None):
    return canonical_json(
        dict(
            format="aep.budget-allocation-head.v1",
            deployment_id=deployment,
            authority_sha256=authority,
            revision=revision + (terminal is not None),
            fence=2 if terminal else 1,
            state="revoked" if terminal else "open",
            publication_revision=revision,
            publication_sha256=publication,
            terminal_operation_id=terminal,
        )
    )


def capacity(publications, verifications, operations, *, terminal):
    """Fixed slots include bounded projections, not learned target row sizes."""
    for number in (publications, verifications, operations):
        _require(type(number) is int and number >= 0)
    _require(type(terminal) is bool)
    _require(publications <= 256 and operations == 1 + publications + verifications + terminal)
    slots = records.SLOTS
    amount = (
        slots["authority"]
        + slots["head"]
        + publications * slots["publication"]
        + verifications * slots["verification"]
        + operations * slots["operation"]
    )
    rows = 2 + publications + verifications + operations
    _require(operations <= (1024 if terminal else 1023), "budget_allocation_capacity")
    _require(rows <= (2048 if terminal else 2047), "budget_allocation_capacity")
    _require(
        amount + (0 if terminal else records.TERMINAL_RESERVE) <= records.METADATA_LIMIT,
        "budget_allocation_capacity",
    )
    return amount, rows


def _pub_subject(pub):
    imported = pub["review_import"]
    return dict(
        tenant_id=pub["tenant_id"],
        policy_id=pub["policy_id"],
        policy_revision=pub["policy_revision"],
        policy_sha256=pub["policy_sha256"],
        source_environment_id=imported["environment_id"],
        import_generation=imported["generation"],
        import_sha256=imported["record_sha256"],
    )


def validate_snapshot(snapshot):
    """Join all retained bytes, projections, immutable ancestry and receipts."""
    _require(type(snapshot) is AllocationSnapshot)
    for name, limit in (("publications", 256), ("operations", 1024), ("verifications", 1022)):
        rows = getattr(snapshot, name)
        _require(type(rows) is tuple and len(rows) <= limit)
    purpose = records.purpose(snapshot.purpose)
    registration = records.registration(snapshot.registration)
    head = records.head(snapshot.head)
    deployment, authority = purpose["identity"]["deployment_id"], digest(snapshot.purpose)
    _require(registration["deployment_id"] == head["deployment_id"] == deployment)
    _require(registration["authority_sha256"] == head["authority_sha256"] == authority)
    _require(registration["registration_operation_id"] == purpose["operation_id"])
    heads = [_head(deployment, authority, 0, None)]
    subjects = {purpose["operation_id"]: ("register", snapshot.registration, 0, None)}
    tenants, previous = {}, None
    for revision, raw in enumerate(snapshot.publications, 1):
        pub = records.publication(raw)
        _require(pub["deployment_id"] == deployment and pub["authority_sha256"] == authority)
        _require(pub["revision"] == revision and pub["previous_publication_sha256"] == previous)
        _require(pub["tenant_id"] not in tenants and pub["operation_id"] not in subjects)
        for name in ("global_policy_sha256", "window_id", "window_start", "window_end"):
            _require(pub[name] == purpose[name])
        _require(pub["recovery_generation"] == purpose["identity"]["recovery_generation"])
        _require(pub["origin"] == {name: purpose[name] for name in records.ORIGIN_FIELDS})
        _require(pub["review_import"]["review_source"] in purpose["review_sources"])
        tenants[pub["tenant_id"]] = (raw, pub)
        previous = digest(raw)
        heads.append(_head(deployment, authority, revision, previous))
        subjects[pub["operation_id"]] = ("publish", raw, revision, _pub_subject(pub))
    _require(head["publication_revision"] == len(snapshot.publications))
    _require(head["publication_sha256"] == previous)
    terminal = head["state"] == "revoked"
    expected = _head(
        deployment, authority, len(snapshot.publications), previous, head["terminal_operation_id"]
    )
    _require(snapshot.head == expected)
    if terminal:
        operation = head["terminal_operation_id"]
        _require(operation not in subjects)
        subjects[operation] = ("revoke", snapshot.head, len(heads), None)
        heads.append(snapshot.head)
    verification_ids = set()
    for raw in snapshot.verifications:
        item = records.verification(raw)
        _require(
            item["deployment_id"] == deployment and item["verification_id"] not in verification_ids
        )
        verification_ids.add(item["verification_id"])
        _require(item["tenant_id"] in tenants)
        tenant_raw, pub = tenants[item["tenant_id"]]
        revision = item["publication_revision"]
        _require(pub["revision"] <= revision <= len(snapshot.publications))
        _require(item["tenant_publication_sha256"] == digest(tenant_raw))
        _require(item["publication_sha256"] == digest(snapshot.publications[revision - 1]))
        for name in (
            "policy_id",
            "policy_revision",
            "policy_sha256",
            "window_id",
            "allocation_fence",
            "recovery_generation",
        ):
            _require(item[name] == pub[name])
        _require(item["environment_id"] == pub["review_import"]["environment_id"])
        _require(item["import_sha256"] == pub["review_import"]["record_sha256"])
        _require(
            all(item["ceiling"][key] <= pub["allocated_vector"][key] for key in item["ceiling"])
        )
        operation = item["allocation_operation_id"]
        _require(operation not in subjects)
        subjects[operation] = (
            "bind_verification",
            raw,
            revision,
            dict(verification_id=item["verification_id"]),
        )
    seen = set()
    for pair in snapshot.operations:
        _require(type(pair) is tuple and len(pair) == 2)
        raw, receipt_raw = pair
        command, receipt = records.command(raw), records.receipt(receipt_raw)
        operation = command["operation_id"]
        _require(operation not in seen and operation in subjects)
        seen.add(operation)
        action, subject_raw, head_index, subject = subjects[operation]
        subject_value = records.PARSERS[
            {
                "register": "registration",
                "publish": "publication",
                "bind_verification": "verification",
                "revoke": "head",
            }[action]
        ](subject_raw)
        _require(command["action"] == action and command["subject"] == subject)
        _require(command["authority_sha256"] == receipt["authority_sha256"] == authority)
        _require(receipt["deployment_id"] == deployment and receipt["operation_id"] == operation)
        _require(receipt["action"] == action and receipt["request_sha256"] == digest(raw))
        _require(receipt["subject_sha256"] == digest(subject_raw))
        joined_head = records.head(heads[head_index])
        _require(receipt["head_sha256"] == digest(heads[head_index]))
        for name in ("revision", "fence", "state"):
            _require(receipt[name] == joined_head[name])
        expected_revision = head_index - 1 if action in ("publish", "revoke") else head_index
        expected_fence = 0 if action == "register" else 1
        _require(
            command["expected_revision"] == expected_revision
            and command["expected_fence"] == expected_fence
        )
        if action != "revoke":
            _require(subject_value["request_sha256"] == digest(raw))
    _require(seen == set(subjects))
    capacity(
        len(snapshot.publications),
        len(snapshot.verifications),
        len(snapshot.operations),
        terminal=terminal,
    )
    return snapshot


def plan_transition(snapshot, raw_command, raw_subject, recorded_at, *, raw_purpose=None):
    """Build an inert complete candidate. No SQL, custody or authority is issued."""
    command = records.command(raw_command)
    records._utc6(recorded_at)
    action = command["action"]
    if snapshot is not None:
        validate_snapshot(snapshot)
        for old_command, old_receipt in snapshot.operations:
            if records.command(old_command)["operation_id"] == command["operation_id"]:
                _require(raw_command == old_command, "budget_allocation_operation_conflict")
                return AllocationPlan(snapshot, old_receipt, True)
        current = records.head(snapshot.head)
        _require(current["state"] == "open", "budget_allocation_revoked")
        _require(action != "register")
        _require(
            command["expected_revision"] == current["revision"]
            and command["expected_fence"] == current["fence"],
            "budget_allocation_cas",
        )
        _require(raw_purpose is None)
        purpose_raw = snapshot.purpose
        registration_raw = snapshot.registration
        pubs, ops, verifications = (
            snapshot.publications,
            snapshot.operations,
            snapshot.verifications,
        )
        deployment, authority = current["deployment_id"], current["authority_sha256"]
        head_raw = snapshot.head
    else:
        _require(action == "register")
        value = records.purpose(raw_purpose)
        purpose_raw, registration_raw = raw_purpose, raw_subject
        deployment, authority = value["identity"]["deployment_id"], digest(raw_purpose)
        _require(command["operation_id"] == value["operation_id"])
        pubs, ops, verifications = (), (), ()
        head_raw = _head(deployment, authority, 0, None)
    _require(command["authority_sha256"] == authority)
    if action == "publish":
        pub = records.publication(raw_subject)
        pubs += (raw_subject,)
        head_raw = _head(deployment, authority, len(pubs), digest(raw_subject))
        _require(pub["revision"] == len(pubs))
    elif action == "bind_verification":
        records.verification(raw_subject)
        verifications += (raw_subject,)
    elif action == "revoke":
        _require(raw_subject is None)
        head_raw = _head(
            deployment,
            authority,
            len(pubs),
            digest(pubs[-1]) if pubs else None,
            command["operation_id"],
        )
        raw_subject = head_raw
    subject_digest = digest(raw_subject)
    head = records.head(head_raw)
    receipt = canonical_json(
        dict(
            format="aep.budget-allocation-receipt.v1",
            deployment_id=deployment,
            operation_id=command["operation_id"],
            action=action,
            request_sha256=digest(raw_command),
            authority_sha256=authority,
            revision=head["revision"],
            fence=head["fence"],
            state=head["state"],
            subject_sha256=subject_digest,
            head_sha256=digest(head_raw),
            recorded_at=recorded_at,
        )
    )
    result = AllocationSnapshot(
        purpose_raw,
        registration_raw,
        head_raw,
        pubs,
        ops + ((raw_command, receipt),),
        verifications,
    )
    validate_snapshot(result)
    return AllocationPlan(result, receipt, False)


async def _original_entry(owner, raw_command, action):
    """Only original context admission; deliberately no publication mutation path."""
    from .configuration_database import _require_asa_owner

    _require_asa_owner(owner)
    command = records.command(raw_command)
    _require(command["action"] == action)

    async def operation():
        await owner._refresh()
        # The original registry check remains on the caller thread/loop after
        # every await. No data-carrier or detached worker can become authority.
        _require_asa_owner(owner)
        _require(not asyncio.current_task().cancelling(), "budget_allocation_cancelled")
        _require(False, "budget_allocation_current_assembly_unavailable")

    return await owner._invoke(operation)


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class _FundingAttempt:
    operation_id: str
    command: bytes
    request_sha256: str
    identity: tuple
    guard: str
    payload: bytes
    funding: object
    verified: "_VerifiedAssembly"
    task: object
    worker: object

    def __reduce_ex__(self, protocol):
        raise TypeError("Attempts cannot be serialized")


# Owned by a single preparation lifetime. Losing this evidence never proves absence.
_ATTEMPTS = {}


def _bound_command(lease, raw_command):
    from .allocation_publisher_source import _assert_current

    connection = _assert_current(lease)
    prepared = lease.prepared
    command = records.command(raw_command)
    _require(prepared.command == raw_command, "budget_allocation_operation_conflict")
    return connection, prepared.state, command


def _start_attempt(lease, raw_command):
    """Capture provenance only. No authority to write or retry follows from this record."""
    from .allocation_publisher_source import _WORKERS

    _, state, command = _bound_command(lease, raw_command)
    _require(state not in _ATTEMPTS, "budget_allocation_recovery")
    attempt = _FundingAttempt(
        command["operation_id"],
        raw_command,
        digest(raw_command),
        lease.identity,
        lease.guards[1],
        state.owner._lineage.payload_raw,
        lease.prepared.funding,
        lease.verified,
        lease.prepared.task,
        _WORKERS[lease.prepared],
    )
    _ATTEMPTS[state] = attempt
    return attempt


def _reconcile_current(lease, raw_command):
    """Read authenticated retained bytes once. A missing receipt never authorizes a send."""
    from ai_support.contracts import strict_json

    from . import application_funding_authority as funding
    from .allocation_publisher_source import _assert_current
    from .budget_allocation_current import _read_snapshot
    from .installation_database_io import validate_payload

    connection, state, command = _bound_command(lease, raw_command)
    prior = _ATTEMPTS.get(state)
    payload = state.owner._lineage.payload_raw
    if prior is not None:
        # Reloading the same bytes at a replacement inode cannot establish continuity.
        funding._check(prior.funding, state)
        _require(
            prior.command == raw_command
            and prior.operation_id == command["operation_id"]
            and prior.request_sha256 == digest(raw_command)
            and prior.funding.raw == lease.prepared.funding.raw
            and prior.verified.confirmed == lease.verified.confirmed
            and prior.verified.application_ack == lease.verified.application_ack
            and prior.payload == payload
            and prior.guard == lease.guards[1]
            and prior.identity[:3] == lease.identity[:3]
            and prior.identity[4:] == lease.identity[4:]
            and prior.identity[3] != lease.identity[3]
            and prior.task is not lease.prepared.task
            and prior.task.done()
            and prior.worker.future is not None
            and prior.worker.future.done()
            and not prior.worker.future.cancelled(),
            "budget_allocation_recovery",
        )
    original = state.joint.publisher
    deployment = original.value["identity"]["deployment_id"]
    snapshot = _read_snapshot(
        connection, validate_payload(strict_json(payload))["binding"], deployment
    )
    _assert_current(lease)
    if snapshot is not None:
        _require(snapshot.purpose == original.raw, "budget_allocation_original_unavailable")
        for saved, receipt in snapshot.operations:
            if records.command(saved)["operation_id"] == command["operation_id"]:
                _require(saved == raw_command, "budget_allocation_operation_conflict")
                return receipt
    if prior is not None:
        status = connection.execute(
            "SELECT pg_catalog.pg_xact_status(%s::xid8)", (prior.identity[3],)
        ).fetchone()
        _assert_current(lease)
        _require(status != ("committed",), "budget_allocation_incomplete")
        _require(status == ("aborted",), "budget_allocation_recovery")
        from . import allocation_publisher_absence as absence
        from .budget_allocation_authority import BudgetAllocationError

        # Only the first allocation on an unchanged, enrolled baseline has
        # a closed absence proof. No supplied snapshot or status is accepted.
        _require(
            snapshot is not None
            and not snapshot.publications
            and not snapshot.verifications
            and prior.verified.accounting == lease.verified.accounting
            and lease not in absence._PROOFS,
            "budget_allocation_incomplete",
        )
        head = records.head(snapshot.head)
        _require(
            head["state"] == "open"
            and head["revision"] == command["expected_revision"] == 0
            and head["fence"] == command["expected_fence"] == 1,
            "budget_allocation_incomplete",
        )
        try:
            absence._verify_genesis(lease)
        except ValueError as exc:
            raise BudgetAllocationError("budget_allocation_incomplete") from exc
        funding._check(prior.funding, state)
        _require(_assert_current(lease) is connection, "budget_allocation_incomplete")
        proof = absence._ProvenAbsent(lease, prior, raw_command)
        absence._PROOFS[lease] = proof
        return proof
    _require(False, "budget_allocation_recovery")
