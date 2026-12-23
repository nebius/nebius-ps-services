"""Owner-only savepoint participant; original outer transaction always owns commit."""

from contextlib import contextmanager

from psycopg.errors import CheckViolation
from psycopg.pq import TransactionStatus

from ai_support.contracts import canonical_json
from ai_support.db.transaction import tenant_transaction
from ai_support.task_context.inputs import (
    LIMITS,
    MIB,
    SAFE_INT,
    SCOPE_FIELDS,
    binary,
    decode,
    encoded,
    exact_correspondence,
    integer,
    measured,
    parse_proposal,
    receipt,
    require,
    scope_values,
    sha,
    text,
    validate_closure,
)
from ai_support.task_context.records import ERROR_CODES, WorkingStateAdmission, WorkingStateError
from ai_support.task_context.schema import (
    KEY,
    TABLE_BYTES,
    charged_row,
    head_bytes,
    head_original_projection,
    lineage,
    metadata_projection,
)
from ai_support.task_context.snapshot import HEAD_BYTES, inspect_head

WHERE_KEY = " AND ".join(name + "=%s" for name in KEY)


def owner_transaction(connection):
    require(
        connection.info.transaction_status == TransactionStatus.INTRANS, "authority_unavailable"
    )
    row = connection.execute("""
        SELECT r.rolname=current_user, d.datdba=r.oid, n.nspowner=r.oid,
          r.rolsuper,r.rolbypassrls,r.rolcreatedb,r.rolcreaterole,r.rolinherit,
          r.rolreplication,r.rolcanlogin
        FROM pg_catalog.pg_roles r,pg_catalog.pg_database d,pg_catalog.pg_namespace n
        WHERE r.rolname=current_user AND d.datname=current_database() AND n.nspname='aep'
    """).fetchone()
    require(
        row == (True, True, True, False, False, False, False, False, False, False),
        "authority_unavailable",
    )


def _one(connection, query, parameters):
    cursor = connection.execute(query, parameters)
    row = cursor.fetchone()
    return (
        None
        if row is None
        else dict(zip((item.name for item in cursor.description), row, strict=True))
    )


def _stored_custody(table, row):
    """Compare fixed stored projections without trusting a caller charge."""
    raw = bytes(row["metadata_bytes"])
    require(raw == canonical_json(metadata_projection(table, row)), "input_binding_mismatch")
    integer(row["counted_bytes"], 1, LIMITS["immutable_metadata_bytes_lifetime"])
    require(
        row["counted_bytes"] == sum(len(row[name]) for name in TABLE_BYTES[table]) + len(raw),
        "input_binding_mismatch",
    )


@contextmanager
def protected_head(connection, scope, *, lock=True):
    values = scope_values(scope)
    owner_transaction(connection)
    existing = connection.execute(
        "SELECT current_setting('aep.tenant_id',true), current_setting('aep.principal_id',true), current_setting('aep.project_id',true)"
    ).fetchone()
    requested = scope.tenant_id, scope.principal_id, scope.application_project_id
    require(
        not any(existing) or tuple(item or "" for item in existing) == requested,
        "authority_unavailable",
    )
    with tenant_transaction(
        connection,
        tenant_id=scope.tenant_id,
        principal_id=scope.principal_id,
        application_project_id=scope.application_project_id,
    ):
        row = _one(
            connection,
            "SELECT * FROM aep.task_context_heads WHERE "
            + WHERE_KEY
            + (" FOR UPDATE" if lock else ""),
            values[:5],
        )
        require(row is not None, "authority_unavailable")
        raw = head_bytes(row)
        head, limits = inspect_head(raw)
        require(
            bytes(row["original_metadata_bytes"]) == canonical_json(head_original_projection(head)),
            "input_binding_mismatch",
        )
        require(
            tuple(head["scope"][name] for name in SCOPE_FIELDS) == values and not head["closed"],
            "authority_unavailable",
        )
        live = connection.execute(
            "SELECT clock_timestamp() < %s::timestamptz",
            (decode(binary(head["original_launch_bytes"]))["budget"]["deadline"],),
        ).fetchone()
        require(live == (True,), "authority_unavailable")
        yield row, raw, head, limits


def prepare_admission(
    *, scope, key, proposal, snapshot_raw, input_raw, indexed_members, active_claims, lifetime_ids
):
    """Pure assembly under the protected lock; no authority is inferred here."""
    head, limits = inspect_head(snapshot_raw)
    require(proposal.expected_revision == head["context_revision"], "revision_conflict")
    for value, cap in (
        (len(proposal.original_bytes), "proposal_original_bytes"),
        (len(proposal.canonical_bytes), "proposal_canonical_bytes"),
        (len(proposal.claims), "claims_per_proposal"),
        (len(proposal.supersedes_claim_ids), "supersessions_per_proposal"),
        (len(key), "idempotency_key_max_characters"),
    ):
        require(value <= limits[cap], "bounded_profile_exceeded")
    decoded = decode(proposal.original_bytes, canonical=False)
    require(measured(decoded) <= limits["json_nodes"], "bounded_profile_exceeded")
    pending = [(decoded, 0)]
    while pending:
        value, depth = pending.pop()
        require(depth <= limits["json_depth"], "bounded_profile_exceeded")
        if type(value) is dict:
            pending.extend((v, depth + 1) for v in value.values())
        elif type(value) is list:
            pending.extend((v, depth + 1) for v in value)
    for name in HEAD_BYTES:
        require(
            len(binary(head[name + "_bytes"])) <= limits["head_byte_field_bytes"],
            "bounded_profile_exceeded",
        )
    input_row, members = validate_closure(input_raw, head=head, limits=limits)
    expected_members = {meta["member_id"]: (meta, raw) for meta, raw in members}
    require(exact_correspondence(indexed_members, expected_members), "input_closure_unavailable")
    aliases = {item["evidence_ref"] for item in input_row["citation_bindings"]}
    from ai_support.task_context.inputs import PROTECTED_KINDS

    require(set(active_claims) == set(head["active_claim_ids"]), "input_closure_unavailable")
    for target in proposal.supersedes_claim_ids:
        require(target in active_claims, "supersession_unavailable")
        require(active_claims[target]["kind"] not in PROTECTED_KINDS, "protected_claim_unresolved")
    for claim in proposal.claims:
        require(claim.claim_id not in lifetime_ids, "claim_identity_conflict")
        require(set(claim.evidence_refs) <= aliases, "input_closure_unavailable")
        require(
            len(claim.text) <= limits["claim_characters"]
            and len(claim.evidence_refs) <= limits["evidence_refs_per_claim"],
            "bounded_profile_exceeded",
        )
    active = sorted(
        (set(active_claims) - set(proposal.supersedes_claim_ids))
        | {item.claim_id for item in proposal.claims}
    )
    require(
        len(active) <= limits["active_claims"]
        and head["accepted_admissions"] < limits["accepted_admissions_lifetime"],
        "bounded_profile_exceeded",
    )
    require(head["context_revision"] < SAFE_INT, "bounded_profile_exceeded")
    revision = head["context_revision"] + 1
    raw_receipt = receipt(scope, key, proposal, revision)
    require(len(raw_receipt) <= limits["receipt_bytes"], "bounded_profile_exceeded")
    identity = decode(raw_receipt)["receipt_id"]
    scope_row = {name: head["scope"][name] for name in KEY}
    full_lineage = lineage(snapshot_raw, input_raw)
    payload = {
        "canonical_proposal_sha256": proposal.canonical_sha256,
        "p1_snapshot_sha256": sha(snapshot_raw),
        "input_receipt_sha256": sha(input_raw),
        "full_lineage_sha256": full_lineage,
        "new_claim_ids": [c.claim_id for c in proposal.claims],
        "supersedes_claim_ids": list(proposal.supersedes_claim_ids),
        "receipt_sha256": sha(raw_receipt),
    }
    admission = charged_row(
        "task_working_state_admissions",
        scope_row
        | {
            "execution_epoch": scope.execution_epoch,
            "recovery_generation": scope.recovery_generation,
            "idempotency_key": key,
            "revision": revision,
            "receipt_id": identity,
            "input_receipt_id": input_row["receipt_id"],
            "payload": payload,
            "original_proposal_bytes": proposal.original_bytes,
            "canonical_proposal_bytes": proposal.canonical_bytes,
            "p1_snapshot_bytes": snapshot_raw,
            "receipt_bytes": raw_receipt,
        },
    )
    rows = [("task_working_state_admissions", admission)]
    for claim in proposal.claims:
        row = charged_row(
            "task_working_claim_versions",
            scope_row
            | {
                "claim_id": claim.claim_id,
                "admission_id": identity,
                "revision": revision,
                "input_receipt_id": input_row["receipt_id"],
                "claim_bytes": claim.original_bytes,
                "payload": {
                    "claim_sha256": sha(claim.original_bytes),
                    "input_receipt_sha256": sha(input_raw),
                    "full_lineage_sha256": full_lineage,
                    "assessment": "unverified",
                },
            },
        )
        rows.append(("task_working_claim_versions", row))
    active_pins = {
        key: sha(canonical_json(value)) for key, value in active_claims.items() if key in active
    }
    active_pins.update({claim.claim_id: sha(claim.original_bytes) for claim in proposal.claims})
    refresh = charged_row(
        "task_context_refresh_intents",
        scope_row
        | {
            "revision": revision,
            "admission_id": identity,
            "input_receipt_id": input_row["receipt_id"],
            "payload": {
                "original_launch_sha256": head["original_launch_sha256"],
                "current_binding_sha256": head["current_binding_sha256"],
                "p1_snapshot_sha256": sha(snapshot_raw),
                "input_receipt_sha256": sha(input_raw),
                "full_lineage_sha256": full_lineage,
                "active_claims": [
                    {"claim_id": key, "claim_sha256": active_pins[key]} for key in active
                ],
                "context_revision": revision,
                "progress_sequence": head["progress_sequence"],
                "disposition": "blocked_required_state",
            },
        },
    )
    rows.append(("task_context_refresh_intents", refresh))
    total = sum(row["counted_bytes"] for _, row in rows)
    require(
        head["retained_metadata_bytes"] + total <= limits["immutable_metadata_bytes_lifetime"],
        "bounded_profile_exceeded",
    )
    envelope = canonical_json(
        {
            "schema_version": 1,
            "p1_snapshot_bytes": encoded(snapshot_raw),
            "p1_snapshot_sha256": sha(snapshot_raw),
            "row_metadata": [
                {
                    "relation": name,
                    "metadata_bytes": encoded(row["metadata_bytes"]),
                    "metadata_sha256": sha(row["metadata_bytes"]),
                }
                for name, row in rows
            ],
        }
    )
    require(len(envelope) <= 16 * MIB, "bounded_profile_exceeded")
    return raw_receipt, envelope, tuple(rows)


def append_working_state(connection, *, scope, input_receipt_id, idempotency_key, proposal_bytes):
    proposal = parse_proposal(proposal_bytes)
    scope_values(scope)
    text(input_receipt_id, 128, private=True)
    text(idempotency_key, 128, private=True)
    try:
        with protected_head(connection, scope) as (_, snapshot_raw, head, _):
            key = scope_values(scope) + (idempotency_key,)
            replay = _one(
                connection,
                "SELECT * FROM aep.task_working_state_admissions WHERE "
                + WHERE_KEY
                + " AND execution_epoch=%s AND recovery_generation=%s AND idempotency_key=%s",
                key,
            )
            if replay is not None:
                require(
                    bytes(replay["canonical_proposal_bytes"]) == proposal.canonical_bytes,
                    "idempotency_conflict",
                )
                _stored_custody("task_working_state_admissions", replay)
                revision = integer(replay["revision"], 1)
                raw = bytes(replay["receipt_bytes"])
                require(
                    raw == receipt(scope, idempotency_key, proposal, revision)
                    and replay["payload"]["receipt_sha256"] == sha(raw)
                    and replay["payload"]["canonical_proposal_sha256"] == proposal.canonical_sha256,
                    "input_binding_mismatch",
                )
                return WorkingStateAdmission(raw, sha(raw), proposal.canonical_sha256, revision)
            require(proposal.expected_revision == head["context_revision"], "revision_conflict")
            row = _one(
                connection,
                "SELECT * FROM aep.task_context_input_receipts WHERE "
                + WHERE_KEY
                + " AND receipt_id=%s",
                (*key[:5], input_receipt_id),
            )
            require(row is not None, "input_closure_unavailable")
            _stored_custody("task_context_input_receipts", row)
            input_raw = bytes(row["original_receipt_bytes"])
            expected_payload = {
                k: v
                for k, v in decode(input_raw, 16 * MIB).items()
                if k not in ("binding_bytes", "input_manifest_bytes")
            }
            expected_payload["original_receipt_sha256"] = sha(input_raw)
            require(expected_payload == row["payload"], "input_closure_unavailable")
            for name in ("binding", "input_manifest"):
                require(
                    bytes(row[name + "_bytes"])
                    == binary(decode(input_raw, 16 * MIB)[name + "_bytes"]),
                    "input_closure_unavailable",
                )
            cursor = connection.execute(
                "SELECT * FROM aep.task_context_input_members WHERE "
                + WHERE_KEY
                + " AND receipt_id=%s ORDER BY member_id LIMIT 10001",
                (*key[:5], input_receipt_id),
            )
            columns = tuple(item.name for item in cursor.description)
            indexed = {}
            for values in cursor:
                member = dict(zip(columns, values, strict=True))
                _stored_custody("task_context_input_members", member)
                require(len(indexed) < LIMITS["closure_members"], "bounded_profile_exceeded")
                meta = {
                    name: member[name]
                    for name in (
                        "member_id",
                        "source_scope",
                        "source_receipt_id",
                        "source_receipt_sha256",
                        "local_node_id",
                        "member_kind",
                        "member_sha256",
                    )
                }
                indexed[member["member_id"]] = (meta, bytes(member["member_bytes"]))
            ids = [claim.claim_id for claim in proposal.claims]
            existing = connection.execute(
                "SELECT claim_id,claim_bytes FROM aep.task_working_claim_versions WHERE "
                + WHERE_KEY
                + " AND claim_id=ANY(%s) LIMIT 81",
                (*key[:5], sorted(set(ids + head["active_claim_ids"]))),
            ).fetchall()
            lifetime = {row[0] for row in existing}
            active = {
                identity: decode(bytes(raw))
                for identity, raw in existing
                if identity in head["active_claim_ids"]
            }
            raw_receipt, envelope, _ = prepare_admission(
                scope=scope,
                key=idempotency_key,
                proposal=proposal,
                snapshot_raw=snapshot_raw,
                input_raw=input_raw,
                indexed_members=indexed,
                active_claims=active,
                lifetime_ids=lifetime,
            )
            result = connection.execute(
                "SELECT aep.task_context_append(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    *scope_values(scope),
                    input_receipt_id,
                    idempotency_key,
                    proposal.original_bytes,
                    proposal.canonical_bytes,
                    raw_receipt,
                    envelope,
                ),
            ).fetchone()
            require(
                result is not None and bytes(result[0]) == raw_receipt, "input_closure_unavailable"
            )
            return WorkingStateAdmission(
                raw_receipt,
                sha(raw_receipt),
                proposal.canonical_sha256,
                head["context_revision"] + 1,
            )
    except CheckViolation as error:
        message = error.diag.message_primary
        if (
            type(message) is str
            and message.startswith("task_context:")
            and message[13:] in ERROR_CODES
        ):
            raise WorkingStateError(message[13:]) from None
        raise
