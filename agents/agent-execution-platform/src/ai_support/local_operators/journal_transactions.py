"""Canonical journal SQL and closed operation records; no connection authority."""

from __future__ import annotations

from dataclasses import asdict

from psycopg.types.json import Jsonb

from ai_support.contracts import canonical_json

from .inputs import RuntimeScope, require, revision, text
from .installation import read_journal_pin
from .journal import (
    InstallationLocator,
    ObjectVersion,
    digest,
    full_scope,
    scope_hash,
    shape,
    validate_entry,
    validate_head,
    validate_pin,
    validate_record,
)
from .journal_storage import RECORD_BYTES, opaque
from .mutation_seal import validate_observation

DATA_BYTES = 3 * RECORD_BYTES
RESULT_BYTES = 3 * RECORD_BYTES
ACTION_FIELDS = {
    "pin": set(),
    "sealed-source": set(),
    "observe": {"operation_id"},
    "reserve": {"predecessor"},
    "settle": {"operation_id", "request", "receipt"},
}


def validate_action(action, data):
    require(type(action) is str and action in ACTION_FIELDS)
    shape(data, ACTION_FIELDS[action])
    require(len(canonical_json(data)) <= DATA_BYTES)
    if action in {"observe", "settle"}:
        text(data["operation_id"])
    return data


class _PinnedCoordinates:
    """Coordinates derived solely from the original payload's validated pin."""

    def __init__(self, pin):
        self.pin = pin
        self.endpoint = pin["endpoint"]

    def values(self):
        return self.pin

    def head_key(self, scope):
        return self.pin["key_prefix"] + "/local-journal/" + scope_hash(scope) + "/head"

    def entry_key(self, scope, sequence):
        return (
            self.pin["key_prefix"]
            + "/local-journal/"
            + scope_hash(scope)
            + "/entries/"
            + str(revision(sequence))
        )


class JournalTransactions:
    def __init__(self, scope, binding, locator):
        self.scope, self.binding, self.locator = scope, binding, locator

    @classmethod
    def from_payload(cls, payload):
        origin = payload["origin"]
        identity = origin["identity"]
        scope = RuntimeScope(
            identity["deployment_id"],
            identity["environment_id"],
            identity["recovery_generation"],
            origin["profile_sha256"],
            origin["original_target"]["control_namespace"]["name"],
        )
        pin = payload["pin_record"]
        return cls(
            scope,
            _PinnedCoordinates(pin["pin"]),
            InstallationLocator(canonical_json(pin["installation"])),
        )

    def pin(self, connection, expected=None):
        row = read_journal_pin(connection, self.scope.key(), self.scope.recovery_generation)
        require(row is not None and row["record"]["installation"] == self.locator.values())
        validate_pin(canonical_json(row["record"]["pin"]), self.scope, self.binding)
        require(expected is None or row["record"] == expected)
        return row["record"]

    def observed_head(self, record, pin):
        shape(record, {"head", "object_version", "etag"})
        raw = canonical_json(record["head"])
        head = validate_head(raw, self.scope, self.binding, pin)
        reference = ObjectVersion.parse(record["object_version"], self.binding.head_key(self.scope))
        require(reference.sha256 == digest(raw) and reference.bytes == len(raw))
        opaque(record["etag"])
        return head

    def request(self, request, pin):
        shape(request, {"entry", "entry_sha256", "entry_bytes", "predecessor"})
        previous = self.observed_head(request["predecessor"], pin)
        require(previous["phase"] == "publishing")
        sequence = revision(previous["sequence"] + 1)
        raw = canonical_json(request["entry"])
        entry = validate_entry(raw, self.scope, self.binding, sequence)
        require(
            type(request["entry_bytes"]) is int
            and request["entry_bytes"] == len(raw)
            and request["entry_sha256"] == digest(raw)
            and entry["previous_sha256"] == previous["event_sha256"]
            and entry["previous_entry"] == previous["entry"]
            and len(canonical_json(request)) <= RECORD_BYTES
        )
        return "publish-" + str(sequence)

    def receipt(self, operation_id, request, receipt, pin):
        require(self.request(request, pin) == operation_id)
        shape(receipt, {"scope", "sequence", "event_sha256", "entry", "observed_head"})
        entry = request["entry"]
        require(
            receipt["scope"] == full_scope(self.scope)
            and type(receipt["sequence"]) is int
            and receipt["sequence"] == entry["sequence"]
            and receipt["event_sha256"] == entry["event_sha256"]
        )
        reference = ObjectVersion.parse(
            receipt["entry"], self.binding.entry_key(self.scope, entry["sequence"])
        )
        require(
            reference.sha256 == request["entry_sha256"]
            and reference.bytes == request["entry_bytes"]
        )
        previous = request["predecessor"]
        expected = {
            **previous["head"],
            "revision": previous["head"]["revision"] + 1,
            "sequence": entry["sequence"],
            "event_sha256": entry["event_sha256"],
            "entry": asdict(reference),
        }
        require(self.observed_head(receipt["observed_head"], pin) == expected)
        require(
            receipt["observed_head"]["object_version"]["version_id"]
            != previous["object_version"]["version_id"]
        )
        require(len(canonical_json(receipt)) <= RECORD_BYTES)

    def freeze_request(self, request, pin):
        shape(request, {"head", "predecessor"})
        previous = self.observed_head(request["predecessor"], pin)
        target = validate_head(canonical_json(request["head"]), self.scope, self.binding, pin)
        require(previous["phase"] == "publishing" and target["phase"] == "frozen")
        require(
            target
            == {
                **previous,
                "revision": revision(previous["revision"] + 1),
                "phase": "frozen",
                "freeze_id": target["freeze_id"],
            }
            and len(canonical_json(request)) <= RECORD_BYTES
        )
        return "freeze-" + digest(canonical_json(target["freeze_id"]))

    def freeze_receipt(self, operation_id, request, receipt, pin):
        require(self.freeze_request(request, pin) == operation_id)
        shape(receipt, {"scope", "freeze_id", "observed_head"})
        require(
            receipt["scope"] == full_scope(self.scope)
            and receipt["freeze_id"] == request["head"]["freeze_id"]
            and self.observed_head(receipt["observed_head"], pin) == request["head"]
            and receipt["observed_head"]["object_version"]["version_id"]
            != request["predecessor"]["object_version"]["version_id"]
            and len(canonical_json(receipt)) <= RECORD_BYTES
        )

    def operation(self, operation_id, row, pin):
        text(operation_id)
        shape(row, {"kind", "request", "request_sha256", "state", "receipt"})
        require(row["request_sha256"] == digest(canonical_json(row["request"])))
        require(row["kind"] in {"publish", "freeze"})
        request = self.request if row["kind"] == "publish" else self.freeze_request
        receipt = self.receipt if row["kind"] == "publish" else self.freeze_receipt
        require(request(row["request"], pin) == operation_id)
        if row["state"] == "pending":
            require(row["receipt"] is None)
        else:
            require(row["state"] == "verified")
            receipt(operation_id, row["request"], row["receipt"], pin)
        return row

    def observe(self, connection, operation_id, pin):
        row = connection.execute(
            "SELECT kind,request,request_sha256,state,receipt FROM aep.local_journal_operations WHERE deployment_id=%s AND environment_id=%s AND recovery_generation=%s AND operation_id=%s",
            (*self.scope.key(), self.scope.recovery_generation, operation_id),
        ).fetchone()
        self.operation(operation_id, row, pin)
        if row["kind"] == "publish":
            entry = row["request"]["entry"]
            source = self.source(connection, entry["sequence"])
            require(all(entry[name] == value for name, value in source.items()))
        return {"operation_id": operation_id, **row}

    def reconciliation(self, operation_id, row, observed, entry_raw, pin):
        """Verify an external target without acknowledging or modifying any row."""
        self.operation(operation_id, row, pin)
        head, request = observed.values(), row["request"]
        if row["kind"] == "freeze":
            receipt = {
                "scope": full_scope(self.scope),
                "freeze_id": head["freeze_id"],
                "observed_head": observed.record(),
            }
            self.freeze_receipt(operation_id, request, receipt, pin)
        else:
            require(entry_raw == canonical_json(request["entry"]))
            receipt = {
                "scope": full_scope(self.scope),
                "sequence": head["sequence"],
                "event_sha256": head["event_sha256"],
                "entry": head["entry"],
                "observed_head": observed.record(),
            }
            self.receipt(operation_id, request, receipt, pin)
        require(row["state"] != "verified" or row["receipt"] == receipt)
        return canonical_json(receipt)

    def source(self, connection, sequence):
        row = connection.execute(
            "SELECT a.sequence,a.previous_sha256,a.event_sha256,a.record FROM aep.local_audit a JOIN aep.local_outbox o USING(deployment_id,environment_id,sequence,event_sha256) WHERE a.deployment_id=%s AND a.environment_id=%s AND a.sequence=%s",
            (*self.scope.key(), sequence),
        ).fetchone()
        require(row is not None)
        validate_record(row["record"], self.scope, sequence)
        require(
            row["event_sha256"] == digest(canonical_json([row["previous_sha256"], row["record"]]))
        )
        return row

    def sealed_source(self, connection):
        """Read the admitted immutable cut and exact bounded source membership."""
        anchor = connection.execute(
            "SELECT recovery_generation,original_installation,epoch,sequence,head_sha256,mutation_seal "
            "FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s",
            self.scope.key(),
        ).fetchone()
        require(
            anchor is not None and anchor["recovery_generation"] == self.scope.recovery_generation
        )
        result = {"state": "sealed", "seal": anchor["mutation_seal"]}
        validate_observation({"origin": anchor["original_installation"]}, result)
        seal = result["seal"]
        # Runtime cannot read completed_enrollment. Its seal value is protected
        # by the exact admitted immutable trigger; do not expand runtime grants.
        require(all(seal[name] == anchor[name] for name in ("epoch", "sequence", "head_sha256")))
        require(seal["sequence"] <= 4096)
        expected = list(range(1, seal["sequence"] + 1))
        audit = connection.execute(
            "SELECT sequence FROM aep.local_audit WHERE deployment_id=%s AND environment_id=%s "
            "ORDER BY sequence LIMIT 4097",
            self.scope.key(),
        ).fetchall()
        outbox = connection.execute(
            "SELECT sequence,external_acknowledgment FROM aep.local_outbox "
            "WHERE deployment_id=%s AND environment_id=%s ORDER BY sequence LIMIT 4097",
            self.scope.key(),
        ).fetchall()
        require([row["sequence"] for row in audit] == expected)
        require([row["sequence"] for row in outbox] == expected)
        require(all(row["external_acknowledgment"] == "verified" for row in outbox))
        return result

    def claim(self, connection, operation_id, kind, request):
        raw = canonical_json(request)
        require(len(raw) <= RECORD_BYTES and kind in {"publish", "freeze"})
        row = connection.execute(
            "INSERT INTO aep.local_journal_operations(deployment_id,environment_id,recovery_generation,operation_id,kind,request,request_sha256) VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING operation_id",
            (
                *self.scope.key(),
                self.scope.recovery_generation,
                operation_id,
                kind,
                Jsonb(request),
                digest(raw),
            ),
        ).fetchone()
        return row is not None

    def reserve(self, connection, predecessor, pin):
        head = self.observed_head(predecessor, pin)
        require(head["phase"] == "publishing")
        sequence = revision(head["sequence"] + 1)
        row = self.source(connection, sequence)
        entry = {
            "format": "aep.local-journal-entry.v1",
            "scope": full_scope(self.scope),
            **row,
            "previous_entry": head["entry"],
        }
        raw = canonical_json(entry)
        request = {
            "entry": entry,
            "entry_sha256": digest(raw),
            "entry_bytes": len(raw),
            "predecessor": predecessor,
        }
        operation_id = self.request(request, pin)
        require(self.claim(connection, operation_id, "publish", request))
        return {"operation_id": operation_id, "request": request}

    def settle(self, connection, operation_id, receipt, *, request=None, publish_only=False):
        pin = self.pin(connection)["pin"]
        row = connection.execute(
            "SELECT kind,request,request_sha256,state,receipt FROM aep.local_journal_operations WHERE deployment_id=%s AND environment_id=%s AND recovery_generation=%s AND operation_id=%s FOR UPDATE",
            (*self.scope.key(), self.scope.recovery_generation, operation_id),
        ).fetchone()
        self.operation(operation_id, row, pin)
        require(request is None or row["request"] == request)
        require(not publish_only or row["kind"] == "publish")
        if row["kind"] == "publish":
            self.receipt(operation_id, row["request"], receipt, pin)
            entry = row["request"]["entry"]
            source = self.source(connection, entry["sequence"])
            require(all(entry[name] == value for name, value in source.items()))
        else:
            self.freeze_receipt(operation_id, row["request"], receipt, pin)
        if row["state"] == "verified":
            require(row["receipt"] == receipt)
        else:
            require(row["state"] == "pending")
            connection.execute(
                "UPDATE aep.local_journal_operations SET state='verified',receipt=%s WHERE deployment_id=%s AND environment_id=%s AND recovery_generation=%s AND operation_id=%s",
                (Jsonb(receipt), *self.scope.key(), self.scope.recovery_generation, operation_id),
            )
        if row["kind"] == "publish":
            connection.execute(
                "UPDATE aep.local_outbox SET external_acknowledgment='verified' WHERE deployment_id=%s AND environment_id=%s AND sequence=%s AND external_acknowledgment='pending'",
                (*self.scope.key(), receipt["sequence"]),
            )
        return {"state": "verified"}

    def execute(self, connection, action, data, pin_record):
        validate_action(action, data)
        self.pin(connection, pin_record)
        if action == "pin":
            return {"pin_record": pin_record}
        if action == "sealed-source":
            return self.sealed_source(connection)
        if action == "observe":
            return self.observe(connection, data["operation_id"], pin_record["pin"])
        if action == "reserve":
            return self.reserve(connection, data["predecessor"], pin_record["pin"])
        return self.settle(connection, **data, publish_only=True)


def validate_result(payload, action, data, result):
    validate_action(action, data)
    require(type(result) is dict and len(canonical_json(result)) <= RESULT_BYTES)
    algorithms = JournalTransactions.from_payload(payload)
    pin = payload["pin_record"]["pin"]
    if action == "pin":
        shape(result, {"pin_record"})
        require(result["pin_record"] == payload["pin_record"])
    elif action == "sealed-source":
        validate_observation(payload, result)
        require(result["state"] == "sealed" and result["seal"]["sequence"] <= 4096)
    elif action == "observe":
        shape(result, {"operation_id", "kind", "request", "request_sha256", "state", "receipt"})
        require(result["operation_id"] == data["operation_id"])
        algorithms.operation(
            data["operation_id"],
            {key: value for key, value in result.items() if key != "operation_id"},
            pin,
        )
    elif action == "reserve":
        shape(result, {"operation_id", "request"})
        require(result["operation_id"] == algorithms.request(result["request"], pin))
        require(result["request"]["predecessor"] == data["predecessor"])
    else:
        shape(result, {"state"})
        require(result["state"] == "verified")
        algorithms.receipt(data["operation_id"], data["request"], data["receipt"], pin)
    return result
