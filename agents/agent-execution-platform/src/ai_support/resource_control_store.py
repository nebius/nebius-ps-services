"""Owner-only C5 transaction participants; receipts remain provisional until commit.

The caller owns the earlier authorization, Run, lease and M47 locks. These
participants authenticate no supplied controller, clock or capacity evidence,
create no connection, and never commit the enclosing transaction.
"""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from dataclasses import replace
from threading import Event

from jsonschema import Draft202012Validator, FormatChecker
from psycopg import sql
from psycopg.pq import TransactionStatus
from referencing import Registry

from ai_support import resource_control_records as records
from ai_support import resource_coverage as coverage
from ai_support import resource_observation_candidates as observations
from ai_support import resource_policy as policy
from ai_support import resource_recovery as recovery
from ai_support.contracts import canonical_json
from ai_support.resource_control_schema import COLUMNS

ControllerFence = records.ControllerFence
CurrentRecoveryFences = records.CurrentRecoveryFences
DurableIngestionReceipt = records.DurableIngestionReceipt
DurableRecoveryReceipt = records.DurableRecoveryReceipt
ExpectedRecoveryHead = records.ExpectedRecoveryHead
RegistrationReceipt = records.RegistrationReceipt
RegistrationStatusReceipt = records.RegistrationStatusReceipt
SourceHeadRevision = records.SourceHeadRevision
StoreScope = records.StoreScope
StoreSnapshot = records.StoreSnapshot
ObservationBatchCandidate = observations.ObservationBatchCandidate
ObservationReceivePins = observations.ObservationReceivePins
RecoveryCoverageCandidate = coverage.RecoveryCoverageCandidate
RecoveryCandidate = recovery.RecoveryCandidate

_SCOPE = ("tenant_id", "application_project_id", "binding_sha256", "resource_generation")
_WHERE = sql.SQL(" AND ").join(sql.SQL("{}=%s").format(sql.Identifier(k)) for k in _SCOPE)
_MAX = 2**53 - 1
_TOTAL_BYTES = 128 * 1024 * 1024
_ORDINARY_BYTES = 112 * 1024 * 1024


def _require(value, code="shape"):
    if not value:
        raise ValueError("resource_control_" + code)


def _sha(value):
    return hashlib.sha256(value).hexdigest()


def _integer(value, minimum=0):
    _require(type(value) is int, "shape")
    _require(minimum <= value <= _MAX, "bounds")


def _id(value):
    _require(type(value) is str and 0 < len(value) <= 128 and "\0" not in value)
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise ValueError("resource_control_shape") from None


def _owner(function, **arguments):
    """Translate only known pure-owner diagnostics; SQL failures never enter here."""
    try:
        return function(**arguments)
    except ValueError as error:
        if str(error).startswith(
            ("observation_batch_", "resource_coverage_", "resource_recovery_", "resource_policy_")
        ):
            raise ValueError("resource_control_candidate") from None
        raise
    except RuntimeError as error:
        if str(error) in (
            "observation_batch_cancelled",
            "resource_coverage_cancelled",
            "resource_recovery_cancelled",
            "resource_policy_cancelled",
        ):
            raise RuntimeError("resource_control_cancelled") from None
        raise


class _Codec:
    def __init__(self, schema_bytes, event):
        self.schema = schema_bytes
        self.event = event

    def cancel(self):
        records._cancel(self.event)

    def encode(self, value):
        return records._encode_resource_control_record(
            value, schema_bytes=self.schema, cancel_event=self.event
        )

    def decode(self, name, raw):
        return records._decode_resource_control_record(
            name, raw, schema_bytes=self.schema, cancel_event=self.event
        )

    def request(self, raw, operation=None):
        value = records._decode_resource_control_request(
            raw, schema_bytes=self.schema, cancel_event=self.event
        )
        _require(operation is None or value.operation == operation)
        return value

    def explicit(self, request, **values):
        """Validate all native arguments before equality, callbacks, or SQL."""
        payload = dict(request.payload)
        payload.update(values)
        proposed = replace(request, payload=tuple(sorted(payload.items())))
        records._encode_resource_control_request(
            proposed, schema_bytes=self.schema, cancel_event=self.event
        )

    def original(self, name, value):
        """Use the original codec's fixed layouts, never a dataclass serializer."""
        _require(name in _ORIGINAL_NAMES)
        ctx = records._Context(self.schema, self.event, records._RECORD)
        captured = records._capture(ctx, value, ("record", name))
        ctx.validate()
        return records._finish(ctx, records._wire(captured, ("record", name)))

    def original_read(self, name, raw):
        _require(name in _ORIGINAL_NAMES)
        ctx = records._Context(self.schema, self.event, records._RECORD)
        parsed = records._parse(raw, records._RECORD)
        result = records._capture(ctx, parsed, ("record", name), wire=True)
        ctx.validate()
        return result


_ORIGINAL_NAMES = (
    "ObservationBatchCandidate",
    "CoverageRegistration",
    "CoverageReceiveCustody",
    "RecoveryCoverageCandidate",
    "RecoveryCandidate",
    "RecoveryState",
    "RecoveryStop",
    "RecoveryAuthority",
    "RecoveryContainment",
)


def _table(name):
    _require(type(name) is str and name in COLUMNS, "storage")
    return sql.Identifier("aep", name)


def _row(name, row):
    if row is None:
        return None
    return {
        column: bytes(value) if type(value) is memoryview else value
        for (column, _, _, _), value in zip(COLUMNS[name], row, strict=True)
    }


def _scope(connection, scope):
    _require(connection.info.transaction_status == TransactionStatus.INTRANS, "transaction")
    row = connection.execute(
        "SELECT current_user,pg_get_userbyid(c.relowner),current_database(),"
        "r.rolsuper,r.rolbypassrls,current_setting('aep.tenant_id',true),"
        "current_setting('aep.project_id',true),current_setting('aep.principal_id',true) "
        "FROM pg_roles r LEFT JOIN pg_class c ON c.oid=to_regclass('aep.tenants') "
        "WHERE r.rolname=current_user"
    ).fetchone()
    _require(
        row is not None and row[0] == row[1] and row[2:5] == ("application_db", False, False),
        "owner",
    )
    binding = json.loads(scope.binding_json)
    _require(
        row[5:]
        == (binding["tenant_id"], binding["application_project_id"], binding["principal_id"]),
        "scope",
    )
    return row[5], row[6], scope.binding_sha256, scope.resource_generation


class _Store:
    def __init__(self, connection, scope, codec):
        self.connection = connection
        self.scope = scope
        self.codec = codec
        self.key = _scope(connection, scope)

    def rows(self, table, tail=sql.SQL(""), parameters=()):
        self.codec.cancel()
        columns = sql.SQL(",").join(sql.Identifier(c[0]) for c in COLUMNS[table])
        query = sql.SQL("SELECT {} FROM {} WHERE {} {}").format(
            columns, _table(table), _WHERE, tail
        )
        return [
            _row(table, row)
            for row in self.connection.execute(query, (*self.key, *parameters)).fetchall()
        ]

    def one(self, table, tail=sql.SQL(""), parameters=()):
        rows = self.rows(table, tail, parameters)
        _require(len(rows) <= 1, "storage")
        return rows[0] if rows else None

    def insert(self, table, **values):
        self.codec.cancel()
        supplied = dict(zip(_SCOPE, self.key, strict=True)) | values
        names = tuple(column[0] for column in COLUMNS[table])
        _require(supplied.keys() == set(names), "storage")
        self.connection.execute(
            sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
                _table(table),
                sql.SQL(",").join(sql.Identifier(name) for name in names),
                sql.SQL(",").join(sql.Placeholder() for _ in names),
            ),
            tuple(supplied[name] for name in names),
        )

    def root_update(self, root, **values):
        """The root is locked; retain an explicit complete predecessor CAS too."""
        self.codec.cancel()
        mutable = {
            "fence_epoch",
            "fence_bytes",
            "registration_revision",
            "registration_status_revision",
            "registration_status",
            "recovery_revision",
            "recovery_state_bytes",
            "stop_bytes",
            "history_sha256",
        }
        _require(values.keys() <= mutable, "storage")
        names = tuple(values)
        changed = self.connection.execute(
            sql.SQL(
                "UPDATE {} SET {} WHERE {} AND fence_epoch=%s AND registration_revision=%s "
                "AND registration_status_revision=%s AND recovery_revision=%s RETURNING fence_epoch"
            ).format(
                _table("resource_control_roots"),
                sql.SQL(",").join(sql.SQL("{}=%s").format(sql.Identifier(n)) for n in names),
                _WHERE,
            ),
            (
                *(values[n] for n in names),
                *self.key,
                root["fence_epoch"],
                root["registration_revision"],
                root["registration_status_revision"],
                root["recovery_revision"],
            ),
        ).fetchone()
        _require(changed is not None, "conflict")

    def lock(self, *, create_budget=False):
        if create_budget:
            self.connection.execute(
                "INSERT INTO aep.resource_control_budgets "
                "(tenant_id,application_project_id,charged_payload_bytes,request_count,binding_count) "
                "VALUES (%s,%s,0,0,0) ON CONFLICT (tenant_id,application_project_id) DO NOTHING",
                self.key[:2],
            )
        budget = self.connection.execute(
            "SELECT charged_payload_bytes,request_count,binding_count FROM aep.resource_control_budgets "
            "WHERE tenant_id=%s AND application_project_id=%s FOR UPDATE",
            self.key[:2],
        ).fetchone()
        _require(budget is not None, "registration")
        root = self.one("resource_control_roots", sql.SQL("FOR UPDATE"))
        if root is not None:
            _require(root["binding_bytes"] == self.scope.binding_json, "identity")
        return root

    def fence(self, root, supplied):
        _require(root is not None, "fence")
        _require(self.codec.encode(supplied) == root["fence_bytes"], "fence")

    def active(self, root, revision=None):
        _require(root is not None and root["registration_status"] == "active", "registration")
        if revision is not None:
            _require(root["registration_revision"] == revision, "registration")
        row = self.one(
            "resource_control_registrations",
            sql.SQL("AND revision=%s"),
            (root["registration_revision"],),
        )
        _require(row is not None, "storage")
        receipt = self.codec.decode("RegistrationReceipt", row["receipt_bytes"])
        request = self.request_row(row["request_id"], "registration")
        payload = dict(request.payload)
        _require(
            row["registration_bytes"]
            == self.codec.original("CoverageRegistration", payload["coverage_registration"])
            and receipt.registration_id == row["registration_id"]
            and receipt.revision == row["revision"]
            and receipt.request_sha256 == _sha(request.canonical_bytes),
            "storage",
        )
        return receipt, payload

    def heads(self):
        rows = self.rows(
            "resource_control_sources", sql.SQL("ORDER BY source_id,source_incarnation FOR UPDATE")
        )
        _require(len(rows) <= 64, "bounds")
        return tuple(
            SourceHeadRevision(
                source_id=row["source_id"],
                source_incarnation=row["source_incarnation"],
                revision=row["revision"],
                last_sequence=row["last_sequence"],
            )
            for row in rows
        )

    def request_row(self, ident, operation):
        row = self.one("resource_control_requests", sql.SQL("AND request_id=%s"), (ident,))
        _require(row is not None and row["operation"] == operation, "custody")
        _require(_sha(row["request_bytes"]) == row["request_sha256"], "custody")
        request = self.codec.request(row["request_bytes"], operation)
        _require(request.scope == self.scope and request.request_id == ident, "custody")
        return request

    def replay(self, request, expected, kind):
        row = self.one(
            "resource_control_requests", sql.SQL("AND request_id=%s"), (request.request_id,)
        )
        if row is None:
            return None
        _require(
            row["operation"] == request.operation
            and row["request_bytes"] == request.canonical_bytes
            and row["expected_bytes"] == expected,
            "conflict",
        )
        _require(
            row["request_sha256"] == _sha(request.canonical_bytes)
            and row["receipt_sha256"] == _sha(row["receipt_bytes"]),
            "storage",
        )
        return self.codec.decode(kind, row["receipt_bytes"])

    def ledger(self, request, expected, receipt):
        raw = self.codec.encode(receipt)
        self.insert(
            "resource_control_requests",
            request_id=request.request_id,
            operation=request.operation,
            request_bytes=request.canonical_bytes,
            request_sha256=_sha(request.canonical_bytes),
            expected_bytes=expected,
            receipt_bytes=raw,
            receipt_sha256=_sha(raw),
        )
        return raw

    def charge(self, *, closure=False):
        """Recount actual physical copies under the project lock, with no caller delta."""
        total = 0
        counts = {}
        for table, columns in COLUMNS.items():
            self.codec.cancel()
            payloads = [
                sql.SQL("coalesce(octet_length({}),0)").format(sql.Identifier(name))
                for name, kind, _, _ in columns
                if kind == "bytea"
            ]
            amount = sql.SQL("+").join(payloads) if payloads else sql.SQL("0")
            row = self.connection.execute(
                sql.SQL(
                    "SELECT count(*),coalesce(sum({}),0) FROM {} "
                    "WHERE tenant_id=%s AND application_project_id=%s"
                ).format(amount, _table(table)),
                self.key[:2],
            ).fetchone()
            counts[table] = row[0]
            total += row[1]
        limit = _TOTAL_BYTES if closure else _ORDINARY_BYTES
        receipts = 4096 if closure else 3840
        _require(
            total <= limit
            and counts["resource_control_requests"] <= receipts
            and counts["resource_control_roots"] <= 256,
            "bounds",
        )
        self.connection.execute(
            "UPDATE aep.resource_control_budgets SET charged_payload_bytes=%s,request_count=%s,binding_count=%s "
            "WHERE tenant_id=%s AND application_project_id=%s",
            (
                total,
                counts["resource_control_requests"],
                counts["resource_control_roots"],
                *self.key[:2],
            ),
        )
        self.codec.cancel()


@contextmanager
def _participant(connection, scope, codec):
    _require(connection.info.transaction_status == TransactionStatus.INTRANS, "transaction")
    codec.cancel()
    with connection.transaction():
        store = _Store(connection, scope, codec)
        yield store
        codec.cancel()


def _preflight(request_bytes, operation, schema_bytes, cancel_event):
    codec = _Codec(schema_bytes, cancel_event)
    request = codec.request(request_bytes, operation)
    return codec, request, dict(request.payload)


def _new_fence(request, supplied):
    _require(request.original_controller_fence == supplied, "fence")


def acquire_controller_fence(
    connection,
    *,
    request_bytes: bytes,
    expected_fence: ControllerFence | None,
    schema_bytes: bytes,
    cancel_event: Event,
) -> ControllerFence:
    codec, request, payload = _preflight(request_bytes, "fence", schema_bytes, cancel_event)
    codec.explicit(request, expected_fence=expected_fence)
    expected = b"null" if expected_fence is None else codec.encode(expected_fence)
    with _participant(connection, request.scope, codec) as store:
        root = store.lock(create_budget=True)
        prior = store.replay(request, expected, "ControllerFence")
        if prior is not None:
            return prior
        if root is None:
            _require(expected_fence is None, "conflict")
            epoch = 1
        else:
            _require(expected_fence is not None and expected == root["fence_bytes"], "conflict")
            epoch = root["fence_epoch"] + 1
            _integer(epoch, 1)
            retained = codec.decode("ControllerFence", root["fence_bytes"])
            if root["registration_revision"] or root["recovery_revision"]:
                _require(payload["receive_clock_id"] == retained.receive_clock_id, "clock")
        evidence = {item.evidence_id: item.content for item in request.evidence}
        result = ControllerFence(
            acquisition_request_id=request.request_id,
            binding_sha256=request.scope.binding_sha256,
            controller_id=payload["controller_id"],
            custody_evidence_sha256=_sha(evidence[payload["custody_evidence_id"]]),
            epoch=epoch,
            predecessor_fence_sha256=None if expected_fence is None else _sha(expected),
            receive_clock_id=payload["receive_clock_id"],
            resource_generation=request.scope.resource_generation,
        )
        raw = codec.encode(result)
        if root is None:
            store.insert(
                "resource_control_roots",
                binding_bytes=request.scope.binding_json,
                fence_epoch=epoch,
                fence_bytes=raw,
                registration_revision=0,
                registration_status_revision=0,
                registration_status="unregistered",
                recovery_revision=0,
                recovery_state_bytes=None,
                stop_bytes=None,
                history_sha256=None,
            )
        else:
            store.root_update(root, fence_epoch=epoch, fence_bytes=raw)
        store.ledger(request, expected, result)
        store.charge(
            closure=root is not None
            and bool(root["registration_revision"] or root["recovery_revision"])
        )
        return result


def record_registration(
    connection,
    *,
    request_bytes: bytes,
    expected_registration_revision: int,
    controller_fence: ControllerFence,
    schema_bytes: bytes,
    cancel_event: Event,
) -> RegistrationReceipt:
    codec, request, payload = _preflight(request_bytes, "registration", schema_bytes, cancel_event)
    codec.explicit(request, expected_registration_revision=expected_registration_revision)
    codec.encode(controller_fence)
    expected = canonical_json(expected_registration_revision)
    reg = payload["coverage_registration"]
    # The actual C3 registration expansion and C4 digest retain their original owners.
    ctx = _owner(coverage._Inputs, schema_bytes=schema_bytes, event=cancel_event)
    metric, condition = _owner(coverage._registration, ctx=ctx, value=reg)
    _owner(
        coverage._qualification,
        ctx=ctx,
        qualification=payload["qualification"],
        recovery=reg.recovery,
        metric=metric,
        condition=condition,
    )
    projection = _owner(recovery._projection, value=reg.recovery, event=cancel_event)
    digest = projection.pop("registration_sha256")
    _require(_sha(canonical_json(projection)) == digest, "identity")
    with _participant(connection, request.scope, codec) as store:
        root = store.lock()
        store.fence(root, controller_fence)
        old = store.one(
            "resource_control_requests", sql.SQL("AND request_id=%s"), (request.request_id,)
        )
        if old is not None:
            # No old active-issuance receipt is replayable through a later revocation.
            status = store.rows(
                "resource_control_registration_status",
                sql.SQL("AND registration_revision=%s ORDER BY status_revision DESC"),
                (expected_registration_revision + 1,),
            )
            _require(bool(status) and status[0]["status"] == "active", "registration")
            result = store.replay(request, expected, "RegistrationReceipt")
            _require(result is not None, "storage")
            return result
        _new_fence(request, controller_fence)
        _require(root["registration_revision"] == expected_registration_revision, "conflict")
        _require(reg.recovery.receive_clock_id == controller_fence.receive_clock_id, "clock")
        revision = expected_registration_revision + 1
        status_revision = root["registration_status_revision"] + 1
        _integer(revision, 1)
        _integer(status_revision, 1)
        result = RegistrationReceipt(
            accepted_at=payload["accepted_pin"].observed_at,
            binding_sha256=request.scope.binding_sha256,
            controller_fence=controller_fence,
            platform_profile_digest=reg.recovery.platform_profile_digest,
            policy_sha256=reg.recovery.policy_sha256,
            profile_sha256=reg.recovery.profile_sha256,
            qualification_receipt_ids=(reg.recovery.qualification_receipt_id,),
            receive_clock_id=reg.recovery.receive_clock_id,
            registration_id=payload["registration_id"],
            registration_sha256=reg.recovery.registration_sha256,
            request_sha256=_sha(request_bytes),
            revision=revision,
            source_assignments=payload["source_assignments"],
            topology_sha256=_sha(payload["topology_json"]),
        )
        heads = store.heads()
        pairs = {(h.source_id, h.source_incarnation) for h in heads}
        new_pairs = {(s.source_id, s.source_incarnation) for s in payload["source_assignments"]}
        _require(len(pairs | new_pairs) <= 64, "bounds")
        _require(
            not store.rows(
                "resource_control_registrations",
                sql.SQL("AND registration_id=%s"),
                (result.registration_id,),
            ),
            "conflict",
        )
        raw = store.ledger(request, expected, result)
        store.insert(
            "resource_control_registrations",
            revision=revision,
            registration_id=result.registration_id,
            registration_bytes=codec.original("CoverageRegistration", reg),
            receipt_bytes=raw,
            request_id=request.request_id,
        )
        store.insert(
            "resource_control_registration_status",
            status_revision=status_revision,
            registration_revision=revision,
            status="active",
            request_id=request.request_id,
            receipt_bytes=raw,
        )
        for source_id, incarnation in sorted(new_pairs - pairs):
            store.insert(
                "resource_control_sources",
                source_id=source_id,
                source_incarnation=incarnation,
                revision=0,
                last_sequence=0,
            )
        store.root_update(
            root,
            registration_revision=revision,
            registration_status_revision=status_revision,
            registration_status="active",
        )
        store.charge()
        return result


def revoke_registration(
    connection,
    *,
    request_bytes: bytes,
    expected_registration_revision: int,
    expected_status_revision: int,
    controller_fence: ControllerFence,
    schema_bytes: bytes,
    cancel_event: Event,
) -> RegistrationStatusReceipt:
    codec, request, payload = _preflight(request_bytes, "revocation", schema_bytes, cancel_event)
    codec.explicit(
        request,
        expected_registration_revision=expected_registration_revision,
        expected_status_revision=expected_status_revision,
    )
    codec.encode(controller_fence)
    expected = canonical_json([expected_registration_revision, expected_status_revision])
    with _participant(connection, request.scope, codec) as store:
        root = store.lock()
        store.fence(root, controller_fence)
        prior = store.replay(request, expected, "RegistrationStatusReceipt")
        if prior is not None:
            return prior
        _new_fence(request, controller_fence)
        registration, _ = store.active(root, expected_registration_revision)
        _require(root["registration_status_revision"] == expected_status_revision, "conflict")
        _require(registration.registration_id == payload["registration_id"], "registration")
        evidence = {item.evidence_id: item.content for item in request.evidence}
        result = RegistrationStatusReceipt(
            controller_fence=controller_fence,
            evidence_sha256=_sha(evidence[payload["revocation_evidence_id"]]),
            prior_status_revision=expected_status_revision,
            registration_id=registration.registration_id,
            request_id=request.request_id,
            request_sha256=_sha(request_bytes),
            status="revoked",
            status_revision=expected_status_revision + 1,
        )
        raw = store.ledger(request, expected, result)
        store.insert(
            "resource_control_registration_status",
            status_revision=result.status_revision,
            registration_revision=expected_registration_revision,
            status="revoked",
            request_id=request.request_id,
            receipt_bytes=raw,
        )
        store.root_update(
            root, registration_status="revoked", registration_status_revision=result.status_revision
        )
        store.charge(closure=True)
        return result


def _ingestion(store, row):
    codec = store.codec
    request = store.request_row(row["request_id"], "ingestion")
    payload = dict(request.payload)
    registration = payload["registration_receipt"]
    receipt = codec.decode("DurableIngestionReceipt", row["receipt_bytes"])
    candidate = codec.original_read("ObservationBatchCandidate", row["candidate_bytes"])
    classified = codec.original_read("RecoveryCoverageCandidate", row["coverage_bytes"])
    custody = codec.original_read("CoverageReceiveCustody", row["custody_bytes"])
    public = json.loads(receipt.observation_receipt)
    _require(
        row["batch_bytes"] == payload["batch_json"]
        and row["batch_sha256"] == _sha(row["batch_bytes"])
        and candidate == payload["batch_candidate"]
        and classified == payload["coverage_candidate"]
        and row["receipt_id"] == payload["receipt_id"] == public["receipt_id"]
        and row["batch_id"] == public["batch_id"]
        and receipt.request_id == row["request_id"]
        and receipt.request_sha256 == _sha(request.canonical_bytes)
        and receipt.batch_candidate_sha256 == _sha(row["candidate_bytes"])
        and receipt.coverage_candidate_sha256 == _sha(row["coverage_bytes"])
        and receipt.custody_sha256 == _sha(row["custody_bytes"])
        and receipt.first_received_pins == payload["first_received_pins"]
        and receipt.registration_id == registration.registration_id
        and receipt.registration_revision == registration.revision
        and receipt.registration_sha256 == registration.registration_sha256,
        "custody",
    )
    _require(custody.current is not None, "custody")
    _require(
        custody.current.original_batch_json == row["batch_bytes"]
        and custody.current.receipt_id == row["receipt_id"]
        and custody.current.first_receive == receipt.first_received_pins
        and custody.current.first_ingestion_candidate == candidate,
        "custody",
    )
    return request, receipt, candidate, classified, custody


def _snapshot(store, root, registration, heads, batch_ids):
    """Bounded one-row-per-origin closure; originals are never copied twice."""
    selected = {}
    pending = list(batch_ids)
    while pending:
        store.codec.cancel()
        ident = pending.pop(0)
        if ident in selected:
            continue
        _require(len(selected) < 64, "bounds")
        row = store.one("resource_control_ingestions", sql.SQL("AND batch_id=%s"), (ident,))
        _require(row is not None, "custody")
        request, receipt, candidate, _, _ = _ingestion(store, row)
        selected[ident] = (row, request, receipt, candidate)
        origins = tuple(sorted({r.originating_batch_id for r in candidate.replay_receipts}))
        _require(origins == dict(request.payload)["originating_batch_ids"], "custody")
        pending.extend(origin for origin in origins if origin not in selected)
        _require(len(set(pending) | selected.keys()) <= 64, "bounds")
    batches, custody, request_ids = [], [], []
    for ident in sorted(selected):
        row, request, receipt, candidate = selected[ident]
        pin = receipt.first_received_pins
        batches.append(
            observations.PriorObservationBatch(
                batch_id=ident,
                canonical_sha256=row["batch_sha256"],
                receipt_id=row["receipt_id"],
                first_received_at=pin.received_at,
                first_received_monotonic_ms=pin.received_monotonic_ms,
                receive_clock_id=pin.receive_clock_id,
            )
        )
        custody.append(
            coverage.CoverageIngestionInput(
                original_batch_json=row["batch_bytes"],
                receipt_id=row["receipt_id"],
                first_receive=pin,
                first_ingestion_candidate=candidate,
            )
        )
        request_ids.append(request.request_id)
    sequence_rows = (
        store.rows(
            "resource_control_sequences",
            sql.SQL(
                "AND originating_batch_id=ANY(%s) ORDER BY source_id,source_incarnation,sequence LIMIT 257"
            ),
            (sorted(selected),),
        )
        if selected
        else []
    )
    _require(len(sequence_rows) <= 256, "bounds")
    retained = []
    for row in sequence_rows:
        original = selected[row["originating_batch_id"]][0]
        bodies = json.loads(original["batch_bytes"])["observations"]
        matches = [b for b in bodies if b["observation_id"] == row["observation_id"]]
        _require(
            len(matches) == 1 and canonical_json(matches[0]) == row["observation_bytes"], "custody"
        )
        _require(_sha(row["observation_bytes"]) == row["observation_sha256"], "custody")
        retained.append(
            observations.RetainedObservationSequence(
                source_id=row["source_id"],
                source_incarnation=row["source_incarnation"],
                sequence=row["sequence"],
                canonical_sha256=row["observation_sha256"],
                observation_id=row["observation_id"],
                originating_batch_id=row["originating_batch_id"],
            )
        )
    state = _prior_state(store, root)
    result = StoreSnapshot(
        controller_fence=store.codec.decode("ControllerFence", root["fence_bytes"]),
        receive_custody=coverage.CoverageReceiveCustody(current=None, retained=tuple(custody)),
        recovery_revision=root["recovery_revision"],
        recovery_state=state,
        registration_receipt=registration,
        registration_status=root["registration_status"],
        registration_status_revision=root["registration_status_revision"],
        replay_snapshot=observations.ObservationReplaySnapshot(
            batches=tuple(batches),
            sequence_heads=tuple(
                observations.ObservationSequenceHead(
                    source_id=h.source_id,
                    source_incarnation=h.source_incarnation,
                    last_sequence=h.last_sequence,
                )
                for h in heads
            ),
            retained_sequences=tuple(retained),
        ),
        retained_request_ids=tuple(sorted(request_ids)),
        scope=store.scope,
        source_heads=heads,
    )
    store.codec.encode(result)
    return result


def _prior_state(store, root):
    if root["recovery_revision"] == 0:
        _require(root["recovery_state_bytes"] is None and root["history_sha256"] is None, "storage")
        return None
    row = store.one(
        "resource_control_recovery_history",
        sql.SQL("AND recovery_revision=%s"),
        (root["recovery_revision"],),
    )
    _require(row is not None, "custody")
    request = store.request_row(row["request_id"], "recovery")
    candidate = dict(request.payload)["candidate"]
    state = candidate.next_state
    _require(state is not None, "storage")
    _require(
        row["state_bytes"]
        == root["recovery_state_bytes"]
        == store.codec.original("RecoveryState", state)
        and row["candidate_bytes"] == store.codec.original("RecoveryCandidate", candidate)
        and row["evidence_bytes"] == request.canonical_bytes
        and row["history_sha256"] == root["history_sha256"] == state.history_sha256
        and row["stop_bytes"] == root["stop_bytes"]
        and state.revision == root["recovery_revision"],
        "custody",
    )
    return state


def read_store_snapshot(
    connection,
    *,
    scope: StoreScope,
    registration_revision: int,
    batch_ids: tuple[str, ...],
    controller_fence: ControllerFence,
    schema_bytes: bytes,
    cancel_event: Event,
) -> StoreSnapshot:
    codec = _Codec(schema_bytes, cancel_event)
    codec.encode(scope)
    codec.encode(controller_fence)
    _integer(registration_revision, 1)
    _require(type(batch_ids) is tuple)
    _require(len(batch_ids) <= 64, "bounds")
    for ident in batch_ids:
        _id(ident)
    _require(batch_ids == tuple(sorted(set(batch_ids))), "identity")
    with _participant(connection, scope, codec) as store:
        root = store.lock()
        store.fence(root, controller_fence)
        registration, _ = store.active(root, registration_revision)
        heads = store.heads()
        return _snapshot(store, root, registration, heads, batch_ids)


def _historical_registration(store, receipt):
    row = store.one(
        "resource_control_registrations", sql.SQL("AND revision=%s"), (receipt.revision,)
    )
    _require(
        row is not None and row["receipt_bytes"] == store.codec.encode(receipt), "registration"
    )
    _registration_revision_active(store, receipt.revision)


def _registration_revision_active(store, revision):
    statuses = store.rows(
        "resource_control_registration_status",
        sql.SQL("AND registration_revision=%s ORDER BY status_revision DESC"),
        (revision,),
    )
    _require(bool(statuses) and statuses[0]["status"] == "active", "registration")


def _origins(store, batch):
    origins = set()
    for body in batch["observations"]:
        rows = store.rows(
            "resource_control_sequences",
            sql.SQL(
                "AND ((source_id=%s AND source_incarnation=%s AND sequence=%s) OR observation_id=%s)"
            ),
            (
                body["source_id"],
                body["source_incarnation"],
                body["sequence"],
                body["observation_id"],
            ),
        )
        _require(len(rows) <= 1, "conflict")
        if rows:
            row = rows[0]
            _require(
                row["observation_bytes"] == canonical_json(body)
                and row["observation_id"] == body["observation_id"],
                "conflict",
            )
            origins.add(row["originating_batch_id"])
    return tuple(sorted(origins))


def _receive_custody(snapshot, payload, candidate):
    # C3's retained input is the exact directly used origin set. The store
    # snapshot has already checked its complete ancestor closure; passing
    # unrelated ancestors to C3 would violate that original owner's contract.
    origins = {row.originating_batch_id for row in candidate.replay_receipts}
    retained = tuple(
        entry
        for entry in snapshot.receive_custody.retained
        if json.loads(entry.original_batch_json)["batch_id"] in origins
    )
    _require(
        {json.loads(entry.original_batch_json)["batch_id"] for entry in retained} == origins,
        "custody",
    )
    return coverage.CoverageReceiveCustody(
        current=coverage.CoverageIngestionInput(
            original_batch_json=payload["batch_json"],
            receipt_id=payload["receipt_id"],
            first_receive=candidate.received_time_pins,
            first_ingestion_candidate=candidate,
        ),
        retained=retained,
    )


def append_ingestion(
    connection,
    *,
    request_bytes: bytes,
    expected_source_heads: tuple[SourceHeadRevision, ...],
    registration_receipt: RegistrationReceipt,
    batch_candidate: ObservationBatchCandidate,
    coverage_candidate: RecoveryCoverageCandidate,
    first_received_pins: ObservationReceivePins,
    controller_fence: ControllerFence,
    schema_bytes: bytes,
    cancel_event: Event,
) -> DurableIngestionReceipt:
    codec, request, payload = _preflight(request_bytes, "ingestion", schema_bytes, cancel_event)
    codec.explicit(
        request,
        expected_source_heads=expected_source_heads,
        registration_receipt=registration_receipt,
        batch_candidate=batch_candidate,
        coverage_candidate=coverage_candidate,
        first_received_pins=first_received_pins,
    )
    codec.encode(controller_fence)
    expected = canonical_json([json.loads(codec.encode(head)) for head in expected_source_heads])
    batch = json.loads(payload["batch_json"])
    with _participant(connection, request.scope, codec) as store:
        root = store.lock()
        store.fence(root, controller_fence)
        current_registration, registration_payload = store.active(root)
        _historical_registration(store, registration_receipt)
        heads = store.heads()
        prior = store.replay(request, expected, "DurableIngestionReceipt")
        if prior is not None:
            return prior
        existing = store.one(
            "resource_control_ingestions", sql.SQL("AND batch_id=%s"), (batch["batch_id"],)
        )
        if existing is not None:
            _require(existing["batch_bytes"] == payload["batch_json"], "conflict")
            original, receipt, *_ = _ingestion(store, existing)
            # A renewed caller registration cannot revive the batch's revoked
            # original registration. Check retained custody before alias replay.
            _historical_registration(store, dict(original.payload)["registration_receipt"])
            return receipt
        _new_fence(request, controller_fence)
        _require(registration_receipt == current_registration, "registration")
        _require(heads == expected_source_heads, "conflict")
        _require(
            not store.rows(
                "resource_control_ingestions",
                sql.SQL("AND receipt_id=%s"),
                (payload["receipt_id"],),
            ),
            "conflict",
        )
        origins = _origins(store, batch)
        _require(origins == payload["originating_batch_ids"], "custody")
        snapshot = _snapshot(store, root, current_registration, heads, origins)
        reg = registration_payload["coverage_registration"]
        _require(first_received_pins.receive_clock_id == controller_fence.receive_clock_id, "clock")
        actual_batch = _owner(
            observations._classify_observation_batch,
            batch_json=payload["batch_json"],
            registration=reg.observation,
            prior=snapshot.replay_snapshot,
            received_at=first_received_pins.received_at,
            received_monotonic_ms=first_received_pins.received_monotonic_ms,
            schema_bytes=schema_bytes,
            cancel_event=cancel_event,
        )
        _require(actual_batch == batch_candidate and actual_batch.disposition == "new", "candidate")
        custody = _receive_custody(snapshot, payload, actual_batch)
        _require(payload["qualification"] == registration_payload["qualification"], "registration")
        _require(payload["correlations"] == registration_payload["correlations"], "clock")
        actual_coverage = _owner(
            coverage._classify_recovery_coverage,
            batch_json=payload["batch_json"],
            registration=reg,
            observation_candidate=actual_batch,
            correlations=payload["correlations"],
            qualification=payload["qualification"],
            received_pins=custody,
            schema_bytes=schema_bytes,
            cancel_event=cancel_event,
        )
        _require(actual_coverage == coverage_candidate, "candidate")
        deltas = {
            (d.source_id, d.source_incarnation): d for d in actual_batch.proposed_sequence_deltas
        }
        next_heads = []
        for head in heads:
            delta = deltas.get((head.source_id, head.source_incarnation))
            if delta is None:
                next_heads.append(head)
                continue
            _require(head.last_sequence == delta.expected_last_sequence, "conflict")
            next_heads.append(
                replace(
                    head, revision=head.revision + 1, last_sequence=delta.proposed_last_sequence
                )
            )
        _require(
            set(deltas) <= {(h.source_id, h.source_incarnation) for h in heads}, "registration"
        )
        candidate_bytes = codec.original("ObservationBatchCandidate", actual_batch)
        coverage_bytes = codec.original("RecoveryCoverageCandidate", actual_coverage)
        custody_bytes = codec.original("CoverageReceiveCustody", custody)
        public = canonical_json(
            {
                "batch_id": batch["batch_id"],
                "receipt_id": payload["receipt_id"],
                "accepted_at": first_received_pins.received_at,
                "observation_ids": list(actual_batch.validated_observation_ids),
            }
        )
        result = DurableIngestionReceipt(
            batch_candidate_sha256=_sha(candidate_bytes),
            batch_sha256=_sha(payload["batch_json"]),
            binding_sha256=request.scope.binding_sha256,
            controller_fence=controller_fence,
            coverage_candidate_sha256=_sha(coverage_bytes),
            custody_sha256=_sha(custody_bytes),
            first_received_pins=first_received_pins,
            observation_receipt=public,
            prior_source_heads=heads,
            registration_id=registration_receipt.registration_id,
            registration_revision=registration_receipt.revision,
            registration_sha256=registration_receipt.registration_sha256,
            request_id=request.request_id,
            request_sha256=_sha(request_bytes),
            resource_generation=request.scope.resource_generation,
            source_heads=tuple(next_heads),
        )
        raw = store.ledger(request, expected, result)
        store.insert(
            "resource_control_ingestions",
            batch_id=batch["batch_id"],
            receipt_id=payload["receipt_id"],
            batch_bytes=payload["batch_json"],
            batch_sha256=result.batch_sha256,
            candidate_bytes=candidate_bytes,
            coverage_bytes=coverage_bytes,
            custody_bytes=custody_bytes,
            receipt_bytes=raw,
            request_id=request.request_id,
        )
        new_ids = {ident for delta in deltas.values() for ident in delta.observation_ids}
        for body, raw_body in zip(
            batch["observations"], actual_batch.validated_observation_bytes, strict=True
        ):
            if body["observation_id"] in new_ids:
                store.insert(
                    "resource_control_sequences",
                    source_id=body["source_id"],
                    source_incarnation=body["source_incarnation"],
                    sequence=body["sequence"],
                    observation_id=body["observation_id"],
                    observation_bytes=raw_body,
                    observation_sha256=_sha(raw_body),
                    originating_batch_id=batch["batch_id"],
                )
        for prior_head, next_head in zip(heads, next_heads, strict=True):
            if prior_head == next_head:
                continue
            changed = connection.execute(
                sql.SQL(
                    "UPDATE aep.resource_control_sources SET revision=%s,last_sequence=%s WHERE {} "
                    "AND source_id=%s AND source_incarnation=%s AND revision=%s AND last_sequence=%s RETURNING revision"
                ).format(_WHERE),
                (
                    next_head.revision,
                    next_head.last_sequence,
                    *store.key,
                    prior_head.source_id,
                    prior_head.source_incarnation,
                    prior_head.revision,
                    prior_head.last_sequence,
                ),
            ).fetchone()
            _require(changed is not None, "conflict")
        store.charge()
        return result


def _recovery_ingestions(store, payload):
    """Join every interval to a stored original C3 result and first receipt."""
    available_metrics, available_conditions = [], []
    identities = payload["ingestion_receipt_ids"]
    _require(len(identities) <= 64, "bounds")
    for ident in identities:
        row = store.one("resource_control_ingestions", sql.SQL("AND receipt_id=%s"), (ident,))
        _require(row is not None, "custody")
        _, _, _, candidate, _ = _ingestion(store, row)
        available_metrics.extend(candidate.intervals)
        available_conditions.extend(candidate.condition_intervals)
    evidence = payload["recovery_evidence"]
    for supplied, available in (
        (evidence.intervals, available_metrics),
        (evidence.condition_intervals, available_conditions),
    ):
        for interval in supplied:
            store.codec.cancel()
            _require(
                interval.ingestion_receipt_id in identities and interval in available, "custody"
            )


def _recovery_head(store, root, payload, heads):
    codec = store.codec
    expected = payload["expected_head"]
    current = payload["current_fences"]
    left, right = json.loads(codec.encode(expected)), json.loads(codec.encode(current))
    _require(all(right[key] == value for key, value in left.items()), "conflict")
    _require(
        expected.recovery_revision == root["recovery_revision"]
        and expected.registration_revision == root["registration_revision"]
        and expected.source_head_revisions == heads
        and expected.stop_sha256
        == (None if root["stop_bytes"] is None else _sha(root["stop_bytes"])),
        "conflict",
    )
    evidence = payload["recovery_evidence"]
    decision = json.loads(evidence.decision_json)
    _require(
        expected.authority_revision == evidence.authority.authorization_revision
        and expected.decision_revision == decision["revision"]
        and expected.lease_epoch == evidence.authority.lease_epoch
        and expected.lease_id == evidence.authority.lease_id
        and current.containment_receipt_sha256 == evidence.containment.receipt_sha256,
        "identity",
    )
    pin = current.owner_clock_pin
    now = payload["now"]
    _require(
        (pin.observed_at, pin.observed_monotonic_ms, pin.receive_clock_id)
        == (now.utc, now.monotonic_ms, now.receive_clock_id),
        "clock",
    )


def _preserved_stop(codec, prior_bytes, candidate, clock):
    stop = candidate.preserved_stop
    _require(candidate.next_state is not None and candidate.next_state.stop == stop, "candidate")
    if stop is None:
        _require(prior_bytes is None, "clock")
        return None
    _require(stop.receive_clock_id == clock, "clock")
    raw = codec.original("RecoveryStop", stop)
    if prior_bytes is not None and raw != prior_bytes:
        original = codec.original_read("RecoveryStop", prior_bytes)
        _require(
            stop.receive_clock_id == original.receive_clock_id
            and (stop.origin_decision_id, stop.origin_revision)
            == (original.origin_decision_id, original.origin_revision)
            and stop.deadline_monotonic_ms is not None
            and original.deadline_monotonic_ms is not None
            and stop.deadline_monotonic_ms < original.deadline_monotonic_ms
            and recovery._date(stop.deadline_utc) < recovery._date(original.deadline_utc),
            "clock",
        )
    return raw


def _recovery_owner_custody(request, payload, codec):
    """Check published original correspondence, never authenticate its producer."""
    codec.cancel()
    evidence = payload["recovery_evidence"]
    current = payload["current_fences"]
    blobs = {blob.evidence_id: blob for blob in request.evidence}
    manifest_blob = blobs.get(evidence.owner_receipt_id)
    _require(
        manifest_blob is not None
        and manifest_blob.media_type == "application/json"
        and _sha(manifest_blob.content) == evidence.owner_receipt_sha256,
        "custody",
    )
    ctx = records._Context(codec.schema, codec.event, records._REQUEST)
    manifest = ctx.doc(manifest_blob.content)
    _require(
        type(manifest) is dict
        and set(manifest)
        == {
            "format",
            "scope",
            "authority",
            "containment",
            "owner_clock_pin",
            "originals",
        },
        "custody",
    )
    _require(manifest["format"] == "aep.resource-recovery-owner-snapshot.v1", "custody")
    _require(
        manifest["scope"] == json.loads(codec.encode(request.scope))
        and manifest["authority"]
        == json.loads(codec.original("RecoveryAuthority", evidence.authority))
        and manifest["containment"]
        == json.loads(codec.original("RecoveryContainment", evidence.containment))
        and manifest["owner_clock_pin"] == json.loads(codec.encode(current.owner_clock_pin)),
        "custody",
    )
    roles = ("decision", "authority", "containment", "reservations", "cancellation", "clock")
    references = manifest["originals"]
    _require(type(references) is dict and set(references) == set(roles), "custody")
    originals = {}
    for role in roles:
        codec.cancel()
        reference = references[role]
        _require(type(reference) is dict and set(reference) == {"evidence_id", "sha256"}, "custody")
        _id(reference["evidence_id"])
        _require(type(reference["sha256"]) is str and len(reference["sha256"]) == 64, "custody")
        _require(reference["evidence_id"] != evidence.owner_receipt_id, "custody")
        blob = blobs.get(reference["evidence_id"])
        _require(blob is not None and _sha(blob.content) == reference["sha256"], "custody")
        originals[role] = blob
    _require(
        payload["owner_evidence_ids"]
        == tuple(
            sorted(
                {
                    evidence.owner_receipt_id,
                    *(reference["evidence_id"] for reference in references.values()),
                }
            )
        ),
        "custody",
    )
    _require(originals["decision"].content == evidence.decision_json, "custody")
    decision = ctx.doc(evidence.decision_json, "ResourceDecision")
    _require(decision["revision"] == current.decision_revision, "identity")
    for role, value in (("authority", evidence.authority), ("containment", evidence.containment)):
        reference = references[role]
        _require(
            (reference["evidence_id"], reference["sha256"])
            == (value.receipt_id, value.receipt_sha256),
            "custody",
        )
    _require(
        (
            evidence.authority.authorization_revision,
            evidence.authority.lease_epoch,
            evidence.authority.lease_id,
        )
        == (current.authority_revision, current.lease_epoch, current.lease_id)
        and evidence.containment.receipt_sha256 == current.containment_receipt_sha256,
        "identity",
    )
    wire = json.loads(request.canonical_bytes)
    snapshot = canonical_json(
        {
            "kind": "resource-reservation-snapshot-v1",
            "version": 1,
            "binding_sha256": request.scope.binding_sha256,
            "resource_generation": request.scope.resource_generation,
            "reservation_snapshot_complete": evidence.reservation_snapshot_complete,
            "reservation_records": wire["payload"]["recovery_evidence"]["reservation_records"],
        }
    )
    _require(len(snapshot) <= records._COMPONENT, "bounds")
    _require(
        originals["reservations"].media_type == "application/json"
        and originals["reservations"].content == snapshot
        and _sha(snapshot) == current.reservation_snapshot_sha256,
        "custody",
    )
    run = ctx.doc(originals["cancellation"].content)
    validator = Draft202012Validator(
        {**ctx.schema, "$ref": "#/$defs/Run"},
        registry=Registry(),
        format_checker=FormatChecker(),
    )
    _require(next(validator.iter_errors(run), None) is None, "custody")
    binding = json.loads(request.scope.binding_json)
    _require(
        all(
            run[key] == binding[key]
            for key in (
                "tenant_id",
                "application_project_id",
                "run_id",
                "case_id",
                "objective_revision",
            )
        )
        and run["case_generation"] == binding["generation"],
        "identity",
    )
    _require(run["cancellation_generation"] == current.cancellation_revision, "identity")
    pin, now = current.owner_clock_pin, payload["now"]
    _require(
        (references["clock"]["evidence_id"], references["clock"]["sha256"])
        == (pin.observation_id, pin.evidence_sha256),
        "custody",
    )
    _require(
        (pin.observed_at, pin.observed_monotonic_ms, pin.receive_clock_id)
        == (now.utc, now.monotonic_ms, now.receive_clock_id),
        "clock",
    )
    codec.cancel()


def commit_recovery_candidate(
    connection,
    *,
    request_id: str,
    request_sha256: str,
    expected_head: ExpectedRecoveryHead,
    current_fences: CurrentRecoveryFences,
    candidate: RecoveryCandidate,
    evidence_bytes: bytes,
    controller_fence: ControllerFence,
    schema_bytes: bytes,
    cancel_event: Event,
) -> DurableRecoveryReceipt:
    codec, request, payload = _preflight(evidence_bytes, "recovery", schema_bytes, cancel_event)
    _id(request_id)
    _require(type(request_sha256) is str and len(request_sha256) == 64)
    _require(request.request_id == request_id and _sha(evidence_bytes) == request_sha256, "custody")
    codec.explicit(
        request, expected_head=expected_head, current_fences=current_fences, candidate=candidate
    )
    codec.encode(controller_fence)
    expected = codec.encode(expected_head)
    _recovery_owner_custody(request, payload, codec)
    with _participant(connection, request.scope, codec) as store:
        root = store.lock()
        store.fence(root, controller_fence)
        registration, registration_payload = store.active(root)
        _registration_revision_active(store, expected_head.registration_revision)
        heads = store.heads()
        prior_receipt = store.replay(request, expected, "DurableRecoveryReceipt")
        if prior_receipt is not None:
            return prior_receipt
        _new_fence(request, controller_fence)
        _require(
            registration_payload["coverage_registration"].recovery == payload["registration"],
            "registration",
        )
        _recovery_head(store, root, payload, heads)
        prior = _prior_state(store, root)
        _require(
            payload["prior_state_sha256"]
            == (None if prior is None else _sha(root["recovery_state_bytes"])),
            "custody",
        )
        _recovery_ingestions(store, payload)
        compiled = _owner(
            policy._compile_resource_policy,
            raw_policy=payload["policy_json"],
            expected_platform_profile_digest=registration.platform_profile_digest,
            schema_bytes=schema_bytes,
            cancel_event=cancel_event,
        )
        _require(compiled == payload["compiler_policy"], "candidate")
        incoming_stop = payload["recovery_evidence"].stop
        _require(
            incoming_stop is None
            or incoming_stop.receive_clock_id == controller_fence.receive_clock_id,
            "clock",
        )
        actual = _owner(
            recovery._evaluate_resource_recovery,
            policy=compiled,
            registration=payload["registration"],
            prior=prior,
            evidence=payload["recovery_evidence"],
            now=payload["now"],
            schema_bytes=schema_bytes,
            cancel_event=cancel_event,
        )
        _require(actual == candidate and actual.next_state is not None, "candidate")
        state = actual.next_state
        _require(
            actual.expected_prior_revision == root["recovery_revision"]
            and state.revision == root["recovery_revision"] + 1,
            "conflict",
        )
        stop_bytes = _preserved_stop(
            codec, root["stop_bytes"], actual, controller_fence.receive_clock_id
        )
        candidate_bytes = codec.original("RecoveryCandidate", actual)
        state_bytes = codec.original("RecoveryState", state)
        result = DurableRecoveryReceipt(
            candidate_sha256=_sha(candidate_bytes),
            controller_fence=controller_fence,
            evidence_sha256=_sha(evidence_bytes),
            history_sha256=state.history_sha256,
            preserved_stop_sha256=None if stop_bytes is None else _sha(stop_bytes),
            prior_recovery_revision=root["recovery_revision"],
            recovery_revision=state.revision,
            request_id=request_id,
            request_sha256=request_sha256,
        )
        raw = store.ledger(request, expected, result)
        store.insert(
            "resource_control_recovery_history",
            recovery_revision=state.revision,
            prior_revision=root["recovery_revision"],
            candidate_bytes=candidate_bytes,
            evidence_bytes=evidence_bytes,
            state_bytes=state_bytes,
            stop_bytes=stop_bytes,
            receipt_bytes=raw,
            history_sha256=state.history_sha256,
            request_id=request_id,
        )
        store.insert(
            "resource_control_outbox",
            recovery_revision=state.revision,
            event="candidate_changed",
            record_bytes=raw,
        )
        store.root_update(
            root,
            recovery_revision=state.revision,
            recovery_state_bytes=state_bytes,
            stop_bytes=stop_bytes,
            history_sha256=state.history_sha256,
        )
        store.charge(
            closure=bool(
                root["recovery_revision"]
                or root["stop_bytes"] is not None
                or stop_bytes is not None
            )
        )
        return result
