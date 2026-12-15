"""First-allocation absence, valid only inside the reconciling transaction.

A clean aborted attempt establishes neither initial spending authority nor
permission to publish. Never expose a transferable token or infer a restart.
"""

from dataclasses import dataclass

from ai_support.domain_budgets.c10_tail_records import C10Head, C10Operation, C10Tail
from ai_support.domain_budgets.c10_tail_storage import _capacity, _enrollment_match, _StoredC10
from ai_support.domain_budgets.enrollment_records import MAX_ROWS, EnrollmentCommand, encode

from . import allocation_assembly_records as assembly_records
from . import allocation_current_custody_records as custody
from . import application_funding_authority as funding
from .allocation_publisher_source import _assert_current
from .budget_allocation_authority import _require
from .c10_source_footprint import _NAMES, _capture_publisher
from .configuration_inputs import digest

_INCOMPLETE = "budget_allocation_incomplete"
_PROOFS = {}


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class _ProvenAbsent:
    lease: object
    attempt: object
    command: bytes

    def __reduce_ex__(self, protocol):
        raise TypeError("Publisher observations cannot be serialized")


def _history(lease):
    connection = _assert_current(lease)
    from ai_support.contracts import strict_json
    from ai_support.domain_budgets.c10_tail_schema import verify_forward_catalog

    from .installation_database_io import validate_payload

    payload = validate_payload(strict_json(lease.prepared.state.owner._lineage.payload_raw))
    verify_forward_catalog(connection, payload["binding"])
    _assert_current(lease)
    heads = connection.execute(
        "SELECT record,source_rows,source_bytes,metadata_rows,metadata_bytes,reserved_rows,reserved_bytes "
        "FROM aep.domain_enrollment_head WHERE singleton LIMIT 2 FOR UPDATE"
    ).fetchall()
    _assert_current(lease)
    _require(len(heads) == 1 and tuple(heads[0][1:]) == _capacity(heads[0][0]), _INCOMPLETE)
    operations = connection.execute(
        "SELECT action,operation_id,record FROM aep.domain_enrollment_operations LIMIT 2"
    ).fetchall()
    _assert_current(lease)
    _require(len(operations) == 1, _INCOMPLETE)
    action, identifier, raw = operations[0]
    request = C10Operation(raw).record["request"]
    _require(
        (action, identifier) == ("enroll", request["operation_id"]) and request["action"] == action,
        _INCOMPLETE,
    )
    tails = connection.execute(
        "SELECT sequence,record FROM aep.domain_enrollment_tail ORDER BY sequence LIMIT %s",
        (MAX_ROWS + 1,),
    ).fetchall()
    _assert_current(lease)
    _require(0 < len(tails) <= MAX_ROWS, _INCOMPLETE)
    for seq, (index, record) in enumerate(tails, 1):
        _require(seq == index == C10Tail(record).record["sequence"], _INCOMPLETE)
    return _StoredC10(heads[0][0], (raw,), tuple(row[1] for row in tails))


def _match_genesis(authority, command, stored, source):
    """The sole supported absence profile is an unchanged enrolled baseline."""
    _require(
        authority.record["domain"] == "application_db" and command.record["action"] == "enroll",
        _INCOMPLETE,
    )
    _require(
        stored.head is not None and len(stored.operations) == len(stored.tails) == 1, _INCOMPLETE
    )
    _require(_enrollment_match(authority, command, stored) == stored.operations[0], _INCOMPLETE)
    head = C10Head(stored.head).record
    _require(
        head["state"] == "enrolled" and head["source_sha256"] == source.source_sha256, _INCOMPLETE
    )
    _require(
        tuple(k for k, _ in source.rows) == _NAMES == tuple(k for k, _ in source.row_counts),
        _INCOMPLETE,
    )
    rows = total = 0
    for (relation, entries), (_, count) in zip(source.rows, source.row_counts, strict=True):
        _require(len(entries) == count, _INCOMPLETE)
        # Even an unrelated tenant, NULL predecessor or orphan is outside
        # first-allocation coverage. No C10 liabilities may predate it.
        if relation.startswith("aep.budget_") or relation in (
            "aep.configuration_verification_grants",
            "aep.configuration_verification_completions",
        ):
            _require(count == 0, _INCOMPLETE)
        rows += count
        total += sum(size for _, _, size in entries)
    _require(
        rows == head["source_rows"] and total == head["source_bytes"] == source.source_bytes,
        _INCOMPLETE,
    )


def _verify_genesis(lease):
    _assert_current(lease)
    joint = lease.prepared.state.joint
    gate = custody.record(lease.gate, "head")
    _require(gate["authority_sha256"] == digest(joint.raw) and gate["state"] == "open", _INCOMPLETE)
    assembly = joint.assembly
    original = assembly.domain_authorities["application_db"]
    original.recheck()
    _require(original._owner is joint.domains["application_db"], _INCOMPLETE)
    authority = original.record
    command = EnrollmentCommand(encode(assembly.intent["domains"]["application_db"]["command"]))
    retained = custody.authority(joint.raw)
    enrolled = retained["domains"]["application_db"]
    _require(
        all(enrolled[k] == authority.record[k] for k in enrolled if k in authority.record)
        and all(
            retained[k] == authority.record[k]
            for k in ("identity", "global_policy_sha256", "window_id", "window_start", "window_end")
        ),
        _INCOMPLETE,
    )
    _require(
        enrolled["enrollment_authority_sha256"] == authority.digest
        and enrolled["enrollment_command_sha256"] == digest(command.canonical_bytes),
        _INCOMPLETE,
    )
    confirmed, raw_ack = lease.verified.confirmed, lease.verified.application_ack
    activation = dict(lease.snapshot.entries).get("activation")
    _require(activation is not None and confirmed == assembly.confirmed, _INCOMPLETE)
    active = custody.record(activation, "activation")
    _require(
        active["authority_sha256"] == digest(joint.raw)
        and active["assembly_head_sha256"] == digest(confirmed),
        _INCOMPLETE,
    )
    from ai_support.domain_budgets.enrollment_records import decode

    from .budget_allocation_records import accounting

    closure = accounting(decode(lease.verified.accounting))
    refs = closure["domains"]
    _require(
        closure["assembly_intent_sha256"]
        == assembly.intent_digest
        == retained["assembly"]["intent_sha256"]
        and closure["assembly_receipt_sha256"] == active["assembly_head_sha256"]
        and active["readbacks"] == {domain: digest(encode(ref)) for domain, ref in refs.items()},
        _INCOMPLETE,
    )
    for domain, ref in refs.items():
        entry = retained["domains"][domain]
        _require(
            ref["authority_sha256"] == entry["enrollment_authority_sha256"]
            and ref["command_sha256"] == entry["enrollment_command_sha256"]
            and all(
                ref[k] == entry[k]
                for k in (
                    "enrollment_id",
                    "database_origin_sha256",
                    "schema_origin_sha256",
                    "binding_sha256",
                )
            ),
            _INCOMPLETE,
        )
    stored = _history(lease)
    source = _capture_publisher(lease)
    _match_genesis(authority, command, stored, source)

    # Compare original authenticated bytes, not just an independently valid
    # reconstruction over the same command and a different initial inventory.
    head = C10Head(stored.head).record
    receipt = C10Operation(stored.operations[0]).record["receipt"]
    ack = assembly_records.acknowledgment(decode(raw_ack))
    _require(
        ack["domain"] == "application_db"
        and ack["intent_sha256"] == assembly.intent_digest
        and ack["authority_sha256"] == authority.digest
        and ack["command_sha256"] == digest(command.canonical_bytes)
        and ack["operation_sha256"] == digest(stored.operations[0])
        and ack["receipt_sha256"] == digest(encode(receipt))
        and ack["head_sha256"] == digest(stored.head)
        and refs["application_db"]["source_sha256"] == source.source_sha256
        and all(
            refs["application_db"][k] == ack[k]
            for k in (
                "receipt_sha256",
                "head_sha256",
                "inventory_sha256",
                "fence",
                "tail_sequence",
                "tail_sha256",
            )
        )
        and ack["tail_sha256"] == digest(stored.tails[0])
        and all(
            ack[k] == head[k]
            for k in ("state", "revision", "fence", "inventory_sha256", "tail_sequence")
        ),
        _INCOMPLETE,
    )
    original.recheck()
    _assert_current(lease)


def _consume(lease, raw, proof):
    from .budget_allocation_publication import _ATTEMPTS

    _require(
        type(proof) is _ProvenAbsent and proof.lease is lease and _PROOFS.get(lease) is proof,
        _INCOMPLETE,
    )
    _PROOFS[lease] = None  # spent until the transaction closes
    _assert_current(lease)
    state = lease.prepared.state
    _require(
        _ATTEMPTS.get(state) is proof.attempt and raw == proof.command == lease.prepared.command,
        _INCOMPLETE,
    )
    funding._check(proof.attempt.funding, state)
    _assert_current(lease)
