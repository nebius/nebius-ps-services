"""Actual runtime SQL over declared synthetic history; not original-producer proof."""

import copy
from dataclasses import asdict
from time import monotonic

import psycopg
import pytest
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from tests.fixtures.installation_database import TLSDatabaseFixture, synthetic_payload
from tests.fixtures.installation_schema import synthetic_application_context, synthetic_projection
from tests.unit.test_local_journal import entry_for

from ai_support.contracts import canonical_json
from ai_support.db.installation_schema import create_schema, lock_schema
from ai_support.local_operators import runtime_journal_child as child
from ai_support.local_operators.installation import insert_journal_pin, insert_platform
from ai_support.local_operators.journal import ZERO, ObjectVersion, digest, full_scope
from ai_support.local_operators.journal_transactions import JournalTransactions
from ai_support.local_operators.mutation_seal import execute as seal

pytestmark = pytest.mark.local_network


@pytest.fixture
def source():
    with TLSDatabaseFixture(migrate_schemas=False) as database:
        payload = synthetic_payload(database)
        owner = JournalTransactions.from_payload(payload)
        head_key = owner.binding.head_key(owner.scope)
        record = payload["pin_record"]
        record["pin"]["head_key"] = head_key
        record["installation"]["genesis_head"]["key"] = head_key
        record["installation"]["pin_sha256"] = digest(canonical_json(record["pin"]))
        payload["origin"]["installation"] = copy.deepcopy(record["installation"])
        payload["schema"] = synthetic_projection(payload["origin"])
        identity = payload["origin"]["identity"]
        key = identity["deployment_id"], identity["environment_id"]
        with database.connect() as connection:
            lock_schema(connection)
            create_schema(connection, payload, synthetic_application_context(payload))
            insert_platform(
                connection, key, identity["recovery_generation"], origin=payload["origin"]
            )
            insert_journal_pin(connection, key, identity["recovery_generation"], record)
        yield database, payload, key


def seed(source, count=3):
    """Declared component history before the product seal, never genuine evidence."""
    database, payload, key = source
    owner = JournalTransactions.from_payload(payload)
    pin = payload["pin_record"]["pin"]

    def observed(head, version):
        raw = canonical_json(head)
        return {
            "head": head,
            "object_version": asdict(
                ObjectVersion(owner.binding.head_key(owner.scope), version, digest(raw), len(raw))
            ),
            "etag": '"' + version + '"',
        }

    previous = observed(
        {
            "format": "aep.local-journal-head.v1",
            "scope": full_scope(owner.scope),
            "initialization_pin": pin,
            "revision": 1,
            "phase": "publishing",
            "sequence": 0,
            "event_sha256": ZERO,
            "entry": None,
            "freeze_id": None,
        },
        "genesis",
    )
    entries = []
    with psycopg.connect(
        database.admin_url, dbname=payload["binding"]["database_name"]
    ) as connection:
        connection.execute("SET LOCAL session_replication_role=replica")
        for sequence in range(1, count + 1):
            entry = entry_for(owner.scope)
            entry.update(
                sequence=sequence,
                previous_sha256=previous["head"]["event_sha256"],
                previous_entry=previous["head"]["entry"],
            )
            entry["record"]["sequence"] = sequence
            entry["event_sha256"] = digest(
                canonical_json([entry["previous_sha256"], entry["record"]])
            )
            raw = canonical_json(entry)
            request = {
                "entry": entry,
                "entry_sha256": digest(raw),
                "entry_bytes": len(raw),
                "predecessor": previous,
            }
            reference = asdict(
                ObjectVersion(
                    owner.binding.entry_key(owner.scope, sequence),
                    "entry-" + str(sequence),
                    digest(raw),
                    len(raw),
                )
            )
            head = {
                **previous["head"],
                "revision": sequence + 1,
                "sequence": sequence,
                "event_sha256": entry["event_sha256"],
                "entry": reference,
            }
            receipt = {
                "scope": full_scope(owner.scope),
                "sequence": sequence,
                "event_sha256": entry["event_sha256"],
                "entry": reference,
                "observed_head": observed(head, "head-" + str(sequence)),
            }
            operation_id = "publish-" + str(sequence)
            owner.receipt(operation_id, request, receipt, pin)
            connection.execute(
                "INSERT INTO aep.local_audit VALUES(%s,%s,%s,%s,%s,%s)",
                (
                    *key,
                    sequence,
                    entry["previous_sha256"],
                    entry["event_sha256"],
                    Jsonb(entry["record"]),
                ),
            )
            connection.execute(
                "INSERT INTO aep.local_outbox VALUES(%s,%s,%s,%s,'verified')",
                (*key, sequence, entry["event_sha256"]),
            )
            connection.execute(
                "INSERT INTO aep.local_journal_operations VALUES(%s,%s,%s,%s,'publish',%s,%s,'verified',%s)",
                (
                    *key,
                    owner.scope.recovery_generation,
                    operation_id,
                    Jsonb(request),
                    digest(canonical_json(request)),
                    Jsonb(receipt),
                ),
            )
            entries.append(entry)
            previous = receipt["observed_head"]
        connection.execute(
            "UPDATE aep.local_platforms SET sequence=%s,head_sha256=%s",
            (count, previous["head"]["event_sha256"]),
        )
    with database.connect() as connection:
        connection.row_factory = dict_row
        result = seal(connection, payload, "seal")
    return result, entries


def invoke(source, action="sealed-source", **data):
    database, payload, _ = source
    with database.connect(runtime=True) as connection:
        return child.transaction(connection, payload, action, data, monotonic() + 20)


def snapshot(source):
    database, _, _ = source
    return {
        name: database.observe(
            "SELECT to_jsonb(t) FROM aep." + name + " t ORDER BY to_jsonb(t)::text"
        )
        for name in ("local_platforms", "local_audit", "local_outbox", "local_journal_operations")
    }


@pytest.mark.parametrize("count", [0, 3])
def test_runtime_named_projection_checks_exact_complete_inventory_without_new_grants(source, count):
    database, _, _ = source
    expected, entries = seed(source, count)
    with (
        database.connect(runtime=True) as connection,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        connection.execute("SELECT completed_enrollment FROM aep.local_platforms")
    before = snapshot(source)
    assert invoke(source) == expected
    for entry in entries:
        row = invoke(source, "observe", operation_id="publish-" + str(entry["sequence"]))
        assert row["state"] == "verified" and row["request"]["entry"] == entry
    assert snapshot(source) == before


@pytest.mark.parametrize(
    "fault",
    [
        "open",
        "missing-audit",
        "missing-outbox",
        "extra-audit",
        "extra-outbox",
        "pending",
        "anchor",
        "foreign-seal",
        "overflow",
    ],
)
def test_incomplete_or_changed_sealed_source_refuses_without_repair(source, fault):
    database, payload, key = source
    expected, entries = seed(source)
    # Explicit privileged negative-fixture drift before the observed action.
    with psycopg.connect(
        database.admin_url, dbname=payload["binding"]["database_name"]
    ) as connection:
        connection.execute("SET LOCAL session_replication_role=replica")
        if fault == "open":
            connection.execute("UPDATE aep.local_platforms SET mutation_seal=NULL")
        elif fault.startswith("missing-"):
            table = "local_audit" if fault == "missing-audit" else "local_outbox"
            connection.execute("DELETE FROM aep." + table + " WHERE sequence=2")
        elif fault == "extra-audit":
            record = {**entries[-1]["record"], "sequence": 4}
            connection.execute(
                "INSERT INTO aep.local_audit VALUES(%s,%s,4,%s,%s,%s)",
                (*key, entries[-1]["event_sha256"], "f" * 64, Jsonb(record)),
            )
        elif fault == "extra-outbox":
            connection.execute(
                "INSERT INTO aep.local_outbox VALUES(%s,%s,4,%s,'verified')", (*key, "f" * 64)
            )
        elif fault == "pending":
            connection.execute(
                "UPDATE aep.local_outbox SET external_acknowledgment='pending' WHERE sequence=2"
            )
        elif fault == "anchor":
            connection.execute("UPDATE aep.local_platforms SET epoch=epoch+1")
        elif fault == "foreign-seal":
            changed = copy.deepcopy(expected["seal"])
            changed["original_installation"]["operation_id"] = "foreign"
            connection.execute("UPDATE aep.local_platforms SET mutation_seal=%s", (Jsonb(changed),))
        else:
            changed = {**expected["seal"], "sequence": 4097}
            connection.execute(
                "UPDATE aep.local_platforms SET sequence=4097,mutation_seal=%s", (Jsonb(changed),)
            )
    before = snapshot(source)
    with pytest.raises(ValueError):
        invoke(source)
    assert snapshot(source) == before


@pytest.mark.parametrize(
    "fault", ["audit-content", "outbox-hash", "stored-request", "missing-receipt"]
)
def test_membership_alone_does_not_substitute_for_independent_entry_join(source, fault):
    database, payload, _ = source
    seed(source)
    with psycopg.connect(
        database.admin_url, dbname=payload["binding"]["database_name"]
    ) as connection:
        connection.execute("SET LOCAL session_replication_role=replica")
        if fault == "audit-content":
            connection.execute(
                "UPDATE aep.local_audit SET record=jsonb_set(record,'{sequence}','2') WHERE sequence=1"
            )
        elif fault == "outbox-hash":
            connection.execute(
                "UPDATE aep.local_outbox SET event_sha256=%s WHERE sequence=1", ("f" * 64,)
            )
        elif fault == "stored-request":
            connection.execute(
                "UPDATE aep.local_journal_operations SET request=jsonb_set(request,'{entry,record,sequence}','2') WHERE operation_id='publish-1'"
            )
        else:
            connection.execute(
                "DELETE FROM aep.local_journal_operations WHERE operation_id='publish-1'"
            )
    before = snapshot(source)
    assert invoke(source)["state"] == "sealed"
    with pytest.raises(ValueError):
        invoke(source, "observe", operation_id="publish-1")
    assert snapshot(source) == before


def test_actual_runtime_transaction_is_readonly_after_original_admission(source, monkeypatch):
    seed(source, 0)
    before = snapshot(source)

    def prohibited_write(_owner, connection):
        assert connection.execute(
            "SELECT current_setting('transaction_read_only') AS mode"
        ).fetchone() == {"mode": "on"}
        connection.execute("UPDATE aep.local_platforms SET epoch=epoch")

    monkeypatch.setattr(JournalTransactions, "sealed_source", prohibited_write)
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        invoke(source)
    assert snapshot(source) == before
