"""Original-owner v3 storage preparation; ordinary writers remain unavailable."""

from contextlib import closing
from dataclasses import dataclass

from ai_support.contracts import canonical_json, strict_json
from ai_support.db.installation_schema import verify_schema as verify_current_schema
from ai_support.deployment_control import configuration_accounting as accounting
from ai_support.deployment_control.c10_source_footprint import _capture_current
from ai_support.deployment_control.c10_source_guard import _assert_current
from ai_support.deployment_control.domain_enrollment_authority import _load

from .c10_tail_records import (
    MODEL_PROFILE,
    C10Head,
    C10Operation,
    C10Receipt,
    C10Tail,
    check_snapshot,
    grant_key,
)
from .c10_tail_transitions import (
    _SOURCE_RESERVE_MAP,
    C10TailPlan,
    _aggregate,
    _head,
    _receipt,
    plan_close,
    validate_history,
)
from .enrollment_records import (
    HEAD_BYTES,
    MAX_ROWS,
    RECORD_BYTES,
    EnrollmentCommand,
    decode,
    digest,
    encode,
    natural,
    require,
    sha,
)
from .source_tail_records import changes_growth, source_key


@dataclass(frozen=True, slots=True, repr=False)
class _StoredC10:
    """Detached historical bytes; neither a lease nor authority for a later write."""

    head: bytes | None
    operations: tuple[bytes, ...]
    tails: tuple[bytes, ...]


def _capacity(head):
    value = C10Head(head).record
    reserve = value["reserves"]
    return (
        value["source_rows"],
        value["source_bytes"],
        value["metadata_rows"],
        value["metadata_bytes"],
        sum(value for name, value in reserve.items() if name.endswith("rows")),
        sum(value for name, value in reserve.items() if name.endswith("bytes"))
        + (reserve["c10_tail_rows"] + reserve["source_tail_rows"]) * RECORD_BYTES,
    )


def _authority(owner, lease):
    _assert_current(owner, lease)
    authority = _load(owner)
    authority.recheck()
    require(authority._owner is owner, "c10_tail_owner")
    _assert_current(owner, lease)
    return authority


def _read(owner, lease, authority):
    connection = owner._opened_connection
    _assert_current(owner, lease)
    payload = strict_json(lease.payload)
    verify_current_schema(connection, payload["binding"], payload["schema"])
    _assert_current(owner, lease)
    row = connection.execute(
        "SELECT record,source_rows,source_bytes,metadata_rows,metadata_bytes,reserved_rows,reserved_bytes "
        "FROM aep.domain_enrollment_head WHERE singleton FOR UPDATE"
    ).fetchone()
    _assert_current(owner, lease)
    operations = connection.execute(
        "SELECT action,operation_id,record FROM aep.domain_enrollment_operations "
        "ORDER BY CASE action WHEN 'enroll' THEN 0 ELSE 1 END LIMIT 3"
    ).fetchall()
    tails = connection.execute(
        "SELECT sequence,record FROM aep.domain_enrollment_tail ORDER BY sequence LIMIT %s",
        (MAX_ROWS + 1,),
    ).fetchall()
    require(len(operations) <= 2 and len(tails) <= MAX_ROWS, "c10_tail_history")
    if row is None:
        require(not operations and not tails, "c10_tail_history")
        result = _StoredC10(None, (), ())
    else:
        require(decode(row[0], HEAD_BYTES).get("schema_version") == 3, "c10_tail_format")
        require(tuple(row[1:]) == _capacity(row[0]), "c10_tail_capacity")
        for action, identity, raw in operations:
            request = C10Operation(raw).record["request"]
            require(
                (request["action"], request["operation_id"]) == (action, identity),
                "c10_tail_history",
            )
        for sequence, raw in tails:
            require(C10Tail(raw).record["sequence"] == sequence, "c10_tail_history")
        result = _StoredC10(
            row[0], tuple(item[2] for item in operations), tuple(item[1] for item in tails)
        )
        validate_history(
            authority=authority.record,
            head=result.head,
            operations=result.operations,
            tails=result.tails,
        )
    authority.recheck()
    _assert_current(owner, lease)
    return result


def _read_current(owner, lease):
    """Read the full bounded stored history in the genuine current original lease."""
    return _read(owner, lease, _authority(owner, lease))


def _enrollment_match(authority, command, stored):
    """Match exact command bytes only after validating the complete retained chain."""
    require(type(command) is EnrollmentCommand)
    request = command.record
    require(
        request["authority_sha256"] == authority.digest
        and request["enrollment_id"] == authority.record["enrollment_id"],
        "domain_enrollment_scope",
    )
    if stored.head is None:
        require(not stored.operations and not stored.tails, "c10_tail_history")
        return None
    validate_history(
        authority=authority, head=stored.head, operations=stored.operations, tails=stored.tails
    )
    matched = None
    for raw in stored.operations:
        operation = C10Operation(raw).record
        if operation["request"]["operation_id"] == request["operation_id"]:
            require(
                encode(operation["request"]) == command.canonical_bytes,
                "domain_enrollment_conflict",
            )
            sequence = operation["receipt"]["sequence"]
            require(
                _receipt(C10Tail(stored.tails[sequence - 1])).canonical_bytes
                == encode(operation["receipt"]),
                "c10_tail_receipt",
            )
            matched = raw
        elif operation["request"]["action"] == request["action"]:
            require(False, "domain_enrollment_conflict")
    return matched


def _replay_enrollment_current(owner, lease, command):
    """Historical receipt recovery performs no source scan, append or admission."""
    authority = _authority(owner, lease)
    stored = _read(owner, lease, authority)
    operation = _enrollment_match(authority.record, command, stored)
    authority.recheck()
    _assert_current(owner, lease)
    return None if operation is None else encode(C10Operation(operation).record["receipt"])


def _close_enrollment_current(owner, lease, command):
    """Fixed reserved metadata effect; no supplied plan, source scan or settlement."""
    authority = _authority(owner, lease)
    stored = _read(owner, lease, authority)
    operation = _enrollment_match(authority.record, command, stored)
    require(command.record["action"] == "close", "domain_enrollment_input")
    if operation is not None:
        return encode(C10Operation(operation).record["receipt"])
    require(stored.head is not None, "domain_enrollment_closed")
    plan = plan_close(
        authority=authority.record,
        command=command,
        head=stored.head,
        tail_anchor=stored.tails[-1],
        operations=stored.operations,
        tails=stored.tails,
    )
    operations = (*stored.operations, plan.operation_or_none)
    tails = (*stored.tails, *plan.appended_tails)
    connection = owner._opened_connection
    with connection.transaction():
        authority.recheck()
        _assert_current(owner, lease)
        changed = connection.execute(
            "UPDATE aep.domain_enrollment_head SET record=%s,source_rows=%s,source_bytes=%s,metadata_rows=%s,metadata_bytes=%s,reserved_rows=%s,reserved_bytes=%s WHERE singleton AND record=%s RETURNING singleton",
            (plan.head, *_capacity(plan.head), stored.head),
        ).fetchone()
        require(changed == (True,), "c10_tail_cas")
        _assert_current(owner, lease)
        request = command.record
        connection.execute(
            "INSERT INTO aep.domain_enrollment_operations (action,operation_id,record) VALUES (%s,%s,%s)",
            (request["action"], request["operation_id"], plan.operation_or_none),
        )
        _assert_current(owner, lease)
        connection.execute(
            "INSERT INTO aep.domain_enrollment_tail (sequence,record) VALUES (%s,%s)",
            (C10Tail(plan.appended_tails[0]).record["sequence"], plan.appended_tails[0]),
        )
        require(
            _read(owner, lease, authority) == _StoredC10(plan.head, operations, tails),
            "c10_tail_incomplete",
        )
        require(
            _enrollment_match(authority.record, command, _StoredC10(plan.head, operations, tails))
            == plan.operation_or_none,
            "c10_tail_receipt",
        )
        authority.recheck()
        _assert_current(owner, lease)
    return plan.receipt


def _grants(owner, lease, authority):
    """Join latest tail snapshots to actual retained C10 originals, not caller DTOs."""
    deployment = authority.record.record["identity"]["deployment_id"]
    connection = owner._opened_connection

    def check():
        _assert_current(owner, lease)

    # Preserve complete ledger/maxima/provenance validation before projection.
    accounting._capture_details(connection, deployment, check)
    result = {}
    with closing(accounting.provenance._read(connection, deployment, check)) as rows:
        for row, _ledger, observation, _evidence in rows:
            check()
            envelope = strict_json(row["grant_record"])
            identity = dict(
                deployment_id=deployment,
                environment_id=row["environment"],
                verification_id=row["verification_id"],
                reservation_id=row["reservation_id"],
                root_ledger_id=row["root"],
                operation_id=row["operation_id"],
                profile=envelope["profile"],
                tenant_policy_sha256=row["policy_sha256"],
                plan_sha256=row["request_sha256"],
                fixture_request_sha256=envelope["fixture_manifest"]["request_sha256"],
                grant_record_sha256=row["grant_sha256"],
                grant_sha256=digest(encode(envelope["grant"], 1024**2)),
            )
            complete = observation["completion"]
            snapshot = dict(
                operation_send_claimed_at=row["operation_send_claimed_at"]
                if identity["profile"] == MODEL_PROFILE
                else None,
                reservation_revision=row["reservation_revision"],
                state=row["state"],
                revoked_at=observation["revoked_at"],
                reservation_request_sha256=row["reservation_request_sha256"],
                reservation_operation_id=row["reservation_operation_id"],
                attempt_id=row["attempt_id"],
                claim_record_sha256=digest(row["claim"]) if row["claim"] is not None else None,
                completion_record_sha256=row["completion_sha256"] if complete else None,
                report_sha256=row["report_sha256"] if complete else None,
                artifacts_sha256=row["artifacts_sha256"] if complete else None,
                completion_terminal_revision=complete["terminal_revision"] if complete else None,
                settled_cost_microunits=row["settled_cost"],
            )
            key = grant_key(identity)
            require(key not in result and len(result) < 1024, "c10_tail_originals")
            qualification = (
                dict(
                    tenant_id=row["operation_tenant_id"],
                    application_project_id=row["operation_application_project_id"],
                    configuration_id=row["operation_configuration_id"],
                    configuration_revision=row["operation_revision"],
                )
                if identity["profile"] == MODEL_PROFILE
                else None
            )
            check_snapshot(identity, snapshot)
            if qualification is not None:
                _qualification_original(connection, row, identity, snapshot, qualification)
            result[key] = identity, snapshot, qualification
    check()
    return result


def _qualification_original(connection, row, identity, snapshot, binding):
    """Match a completed model grant to its actual immutable Q and retained blobs."""
    from ai_support.model_configurations.qualification import _time, decode_model_qualification
    from ai_support.model_configurations.qualification_store import operation_context

    found = connection.execute(
        "SELECT configuration_id,revision,qualification_id,deployment_id,environment_id,"
        "completion_sha256,qualification_bytes,qualification_sha256,approval_bytes,request_bytes,"
        "response_bytes,transcript_bytes,observation_bytes,valid_until "
        "FROM aep.project_model_qualifications WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s",
        (binding["tenant_id"], binding["application_project_id"], identity["operation_id"]),
    ).fetchone()
    if snapshot["state"] != "completed":
        require(found is None, "c10_qualification_originals")
        return
    require(found is not None, "c10_qualification_missing")
    retained = decode_model_qualification(bytes(found[6]))
    value = retained.record
    context = operation_context(row["operation_context"])
    report = strict_json(row["report"], max_bytes=2 * 1024**2)
    operation = strict_json(row["operation_record"])
    terminal = "succeeded" if value["status"] == "succeeded" else "failed"
    require(
        row["operation_state"] == operation["state"] == terminal
        and operation["blocking_codes"] == value["blocking_codes"] == report["blocking_codes"]
        and report["status"] == value["status"],
        "c10_qualification_originals",
    )
    require(
        found[:6]
        == (
            binding["configuration_id"],
            binding["configuration_revision"],
            value["qualification_id"],
            identity["deployment_id"],
            identity["environment_id"],
            strict_json(row["completion_record"])["receipt_sha256"],
        )
        and retained.digest == found[7]
        and value["operation_id"] == identity["operation_id"]
        and value["project_revision"] == context["project_revision"]
        and value["connection_revision"] == context["connection_revision"]
        and value["authority"] == context["authority"]
        and value["grant"] == strict_json(row["grant_record"])["grant"]
        and value["grant_sha256"] == identity["grant_sha256"]
        and value["completion"] == strict_json(row["completion_record"])
        and value["reservation"]["reservation_id"] == identity["reservation_id"]
        and bytes(found[8]) == canonical_json(context["approval_document"])
        and digest(bytes(found[9])) == report["request_sha256"]
        and found[10] is not None
        and digest(bytes(found[10])) == report["response_sha256"]
        and digest(bytes(found[11])) == value["executor_transcript_sha256"]
        and digest(bytes(found[12])) == value["independent_observations_sha256"]
        and _time(value["valid_until"]) == found[13],
        "c10_qualification_originals",
    )


def _source_current(owner, lease, authority, head, tails):
    current = C10Head(head).record
    captured = _capture_current(owner, lease)
    require(current["source_sha256"] == captured.source_sha256, "c10_tail_source_originals")
    # Cumulative positive charges can exceed current physical bytes after shrink.
    require(
        current["source_rows"] >= sum(n for _, n in captured.row_counts)
        and current["source_bytes"] >= captured.source_bytes,
        "c10_tail_source_originals",
    )
    latest = {}
    for raw in tails:
        value = C10Tail(raw).record
        if value["kind"] == "c10":
            request = value["body"]["request"]
            latest[grant_key(request["identity"])] = (
                request["identity"],
                request["after"],
                request["qualification_binding"],
            )
    require(latest == _grants(owner, lease, authority), "c10_tail_originals")


def _prefix_head(authority, operations, tails):
    """Reconstruct historical CAS bytes from the already validated retained prefix."""
    initial = C10Operation(operations[0]).record["receipt"]["sequence"]
    enrollment = C10Tail(tails[initial - 1]).record["body"]
    rows, bytes_ = enrollment["source_rows"], enrollment["source_bytes"]
    source = enrollment["inventory_sha256"]
    latest, sources = {}, {}
    for raw in tails:
        value = C10Tail(raw).record
        if value["kind"] == "source":
            request = value["body"]["request"]
            sources[source_key(request["identity"])] = value["body"]["reserve_after"]
            added_rows, added_bytes = changes_growth(request["changes"])
            rows += added_rows
            bytes_ += added_bytes
            source = request["source_after_sha256"]
        elif value["kind"] == "c10":
            request = value["body"]["request"]
            latest[grant_key(request["identity"])] = value["body"]["reserve_after"]
            if value["sequence"] > initial:
                source = request["source_after_sha256"]
                rows += sum(n for k, n in request["growth"].items() if k.endswith("rows"))
                bytes_ += sum(n for k, n in request["growth"].items() if k.endswith("bytes"))
    aggregate = _aggregate(latest.values())
    for reserve in sources.values():
        for name, target in _SOURCE_RESERVE_MAP.items():
            aggregate[target] += reserve[name]
    head = _head(
        authority,
        "closed" if len(operations) == 2 else "enrolled",
        enrollment["inventory_sha256"],
        source,
        rows,
        bytes_,
        C10Tail(tails[-1]),
        len(latest),
        aggregate,
        len(sources),
    ).canonical_bytes
    validate_history(authority=authority, head=head, operations=operations, tails=tails)
    return head


def _expected(plan):
    if plan.expected_head_sha256 is None:
        require(
            plan.expected_tail_sequence is None and plan.expected_tail_sha256 is None,
            "c10_tail_cas",
        )
    else:
        sha(plan.expected_head_sha256)
        sha(plan.expected_tail_sha256)
        natural(plan.expected_tail_sequence, MAX_ROWS)
        require(plan.expected_tail_sequence > 0, "c10_tail_cas")


def _retained(plan, stored):
    _expected(plan)
    receipt = C10Receipt(plan.receipt)
    sequence = receipt.record["sequence"]
    if sequence > len(stored.tails):
        return False
    if _receipt(C10Tail(stored.tails[sequence - 1])).canonical_bytes != plan.receipt:
        return False
    if plan.replay:
        require(
            not plan.appended_tails and plan.operation_or_none is None and plan.head == stored.head,
            "c10_tail_replay",
        )
        current = C10Head(stored.head).record
        require(
            (plan.expected_head_sha256, plan.expected_tail_sequence, plan.expected_tail_sha256)
            == (digest(stored.head), current["tail_sequence"], current["tail_sha256"]),
            "c10_tail_replay",
        )
    else:
        require(bool(plan.appended_tails), "c10_tail_replay")
        first = C10Tail(plan.appended_tails[0]).record["sequence"]
        require(1 <= first <= sequence, "c10_tail_replay")
        require(
            first == 1 or first > C10Operation(stored.operations[0]).record["receipt"]["sequence"],
            "c10_tail_replay",
        )
        require(first == (plan.expected_tail_sequence or 0) + 1, "c10_tail_replay")
        require(
            plan.expected_tail_sha256 == (digest(stored.tails[first - 2]) if first > 1 else None),
            "c10_tail_replay",
        )
        require((plan.expected_head_sha256 is None) == (first == 1), "c10_tail_replay")
        require(tuple(stored.tails[first - 1 : sequence]) == plan.appended_tails, "c10_tail_replay")
        prefix_operations = tuple(
            raw
            for raw in stored.operations
            if C10Operation(raw).record["receipt"]["sequence"] <= sequence
        )
        matching_operation = next(
            (
                raw
                for raw in prefix_operations
                if C10Operation(raw).record["receipt"]["sequence"] == sequence
            ),
            None,
        )
        require(plan.operation_or_none == matching_operation, "c10_tail_replay")
        if first > 1:
            earlier_operations = tuple(
                raw
                for raw in prefix_operations
                if C10Operation(raw).record["receipt"]["sequence"] < first
            )
            previous_head = _prefix_head(
                _authority_record(plan.head), earlier_operations, stored.tails[: first - 1]
            )
            require(plan.expected_head_sha256 == digest(previous_head), "c10_tail_replay")
        validate_history(
            authority=_authority_record(plan.head),
            head=plan.head,
            operations=prefix_operations,
            tails=stored.tails[:sequence],
        )
    return True


def _authority_record(head):
    from .c10_tail_records import authority_record

    return authority_record(C10Head(head).record["authority"])


def _persist_current(owner, lease, plan: C10TailPlan, change):
    """Persist only inside the opaque participant's source+metadata savepoint."""
    from ai_support.deployment_control.c10_source_delta import _assert_change, _validate_change

    _assert_change(owner, lease, change)
    require(change.persisted is None, "c10_source_change_used")
    authority = _authority(owner, lease)
    stored = _read(owner, lease, authority)
    require(stored == change.stored, "c10_tail_cas")
    require(type(plan) is C10TailPlan and type(plan.replay) is bool)
    _expected(plan)
    require(type(plan.appended_tails) is tuple and len(plan.appended_tails) <= 1025)
    C10Head(plan.head)
    C10Receipt(plan.receipt)
    require(
        _authority_record(plan.head).canonical_bytes == authority.record.canonical_bytes,
        "c10_tail_scope",
    )
    if stored.head is not None and _retained(plan, stored):
        _validate_change(owner, lease, change, plan, stored, replay=True)
        _source_current(owner, lease, authority, stored.head, stored.tails)
        change.after = _capture_current(owner, lease)
        change.persisted = stored
        authority.recheck()
        _assert_current(owner, lease)
        return plan.receipt
    require(not plan.replay and bool(plan.appended_tails), "c10_tail_replay")
    current = C10Head(stored.head).record if stored.head is not None else None
    require(
        (plan.expected_head_sha256, plan.expected_tail_sequence, plan.expected_tail_sha256)
        == (
            (digest(stored.head), current["tail_sequence"], current["tail_sha256"])
            if current
            else (None, None, None)
        ),
        "c10_tail_cas",
    )
    require(current is None or len(plan.appended_tails) == 1, "c10_tail_history")
    operations = (
        *stored.operations,
        *((plan.operation_or_none,) if plan.operation_or_none is not None else ()),
    )
    tails = (*stored.tails, *plan.appended_tails)
    validate_history(authority=authority.record, head=plan.head, operations=operations, tails=tails)
    require(_receipt(C10Tail(tails[-1])).canonical_bytes == plan.receipt, "c10_tail_receipt")
    after = _validate_change(owner, lease, change, plan, stored, replay=False)
    _source_current(owner, lease, authority, plan.head, tails)
    connection = owner._opened_connection
    with connection.transaction():
        authority.recheck()
        _assert_current(owner, lease)
        values = (plan.head, *_capacity(plan.head))
        if current is None:
            connection.execute(
                "INSERT INTO aep.domain_enrollment_head (singleton,record,source_rows,source_bytes,metadata_rows,metadata_bytes,reserved_rows,reserved_bytes) VALUES (true,%s,%s,%s,%s,%s,%s,%s)",
                values,
            )
        else:
            changed = connection.execute(
                "UPDATE aep.domain_enrollment_head SET record=%s,source_rows=%s,source_bytes=%s,metadata_rows=%s,metadata_bytes=%s,reserved_rows=%s,reserved_bytes=%s WHERE singleton AND record=%s RETURNING singleton",
                (*values, stored.head),
            ).fetchone()
            require(changed == (True,), "c10_tail_cas")
        if plan.operation_or_none is not None:
            request = C10Operation(plan.operation_or_none).record["request"]
            connection.execute(
                "INSERT INTO aep.domain_enrollment_operations (action,operation_id,record) VALUES (%s,%s,%s)",
                (request["action"], request["operation_id"], plan.operation_or_none),
            )
        for raw in plan.appended_tails:
            _assert_current(owner, lease)
            connection.execute(
                "INSERT INTO aep.domain_enrollment_tail (sequence,record) VALUES (%s,%s)",
                (C10Tail(raw).record["sequence"], raw),
            )
        require(
            _read(owner, lease, authority) == _StoredC10(plan.head, operations, tails),
            "c10_tail_incomplete",
        )
        _source_current(owner, lease, authority, plan.head, tails)
        authority.recheck()
        _assert_current(owner, lease)
    change.after = after
    change.persisted = _StoredC10(plan.head, operations, tails)
    return plan.receipt
