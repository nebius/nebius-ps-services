"""Exercise current-event correspondence with inert writers and real local joins."""

import json
import sqlite3
from contextlib import closing, contextmanager

import pytest
from tests.unit.test_knowledge_grant_federation import Database, project
from tests.unit.test_knowledge_grant_tail import _journal

from ai_support.access import knowledge_grant_tail as tail
from ai_support.contracts import canonical_json
from ai_support.knowledge.grant_admission_records import digest


class Reader:
    def __init__(self, source, db):
        self.source, self.db = source, db
        self.tenant = "t"

    def execute(self, query, params):
        assert query.lstrip().startswith("SELECT")
        if " AS originals" in query or "aep.knowledge_grant_authorization_delivery" in query:
            return self.db.execute(query.replace("%s", "?"), params)
        return self.source.execute(query, params)


@contextmanager
def fixture(kind):
    if kind == "federation":
        source = Database()
        row = project(source)
    else:
        source = _journal(kind)
        row = source.read()
    event = row["event_id"]
    raw = canonical_json(row)
    with closing(sqlite3.connect(":memory:")) as db:
        reader = Reader(source, db)
        db.create_function("octet_length", 1, lambda b: len(b) if b is not None else None)
        db.create_function(
            "current_setting", 2, lambda k, missing: reader.tenant if k == "aep.tenant_id" else None
        )
        db.execute("ATTACH DATABASE ':memory:' AS aep")
        db.execute("CREATE TABLE aep.tenants(tenant_id,authorization_revision)")
        db.execute("INSERT INTO aep.tenants VALUES('t',11)")
        for name in ("access_audit", "tenant_access_audit"):
            db.execute(f"CREATE TABLE aep.{name}(tenant_id,event_id,metadata)")
        db.execute(
            "CREATE TABLE aep.federation_disablements(tenant_id,event_id,authorization_after)"
        )
        if kind == "federation":
            db.execute("INSERT INTO aep.federation_disablements VALUES('t',?,11)", (event,))
        else:
            table = "access_audit" if row["family"] == "project" else "tenant_access_audit"
            db.execute(
                f"INSERT INTO aep.{table} VALUES('t',?,?)",
                (event, json.dumps(source.data["metadata"])),
            )
        db.execute("""CREATE TABLE aep.knowledge_grant_authorization_delivery
                (tenant_id,event_id,tenant_authorization_revision,wire_bytes,wire_sha256)""")
        db.execute(
            "INSERT INTO aep.knowledge_grant_authorization_delivery VALUES('t',?,11,?,?)",
            (event, raw, digest(raw)),
        )
        db.execute("PRAGMA query_only=on")
        yield reader, row


@pytest.mark.parametrize(
    "kind",
    [
        "grant",
        "delete",
        "membership",
        "suspend",
        "session",
        "principal",
        "added",
        "catalog",
        "assignment",
        "project-assignment",
        "create",
        "role",
        "federation",
    ],
)
def test_unique_current_event_checks_both_directions(kind):
    with fixture(kind) as (reader, row):
        before = reader.db.total_changes
        for _ in range(2):
            assert (
                tail._verify_current_delivery(reader, tenant_id="t", event_id=row["event_id"])
                is None
            )
        assert reader.db.total_changes == before


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "orphan",
        "substitute",
        "digest",
        "changed",
        "different",
        "extra-event",
        "extra-revision",
        "other-journal",
        "foreign",
        "scope",
        "oversize",
        "null",
        "advance",
    ],
)
def test_no_missing_misclassified_or_colliding_delivery(fault):
    with fixture("session") as (reader, row):
        db = reader.db
        db.execute("PRAGMA query_only=off")
        delivery = "aep.knowledge_grant_authorization_delivery"
        if fault == "missing":
            db.execute(f"DELETE FROM {delivery}")
        elif fault == "orphan":
            db.execute("DELETE FROM aep.tenant_access_audit")
        elif fault == "substitute":
            raw = canonical_json(row | dict(effect="retain", affected_user_id=None))
            db.execute(f"UPDATE {delivery} SET wire_bytes=?,wire_sha256=?", (raw, digest(raw)))
        elif fault == "digest":
            db.execute(f"UPDATE {delivery} SET wire_sha256=?", ("0" * 64,))
        elif fault == "changed":
            db.execute(f"UPDATE {delivery} SET tenant_authorization_revision=10")
        elif fault == "different":
            db.execute(f"UPDATE {delivery} SET event_id='other'")
        elif fault == "extra-event":
            db.execute(f"INSERT INTO {delivery} VALUES('t',?,12,NULL,NULL)", (row["event_id"],))
        elif fault == "extra-revision":
            db.execute(f"INSERT INTO {delivery} VALUES('t','other',11,NULL,NULL)")
        elif fault == "other-journal":
            db.execute("INSERT INTO aep.federation_disablements VALUES('t','other',11)")
        elif fault == "foreign":
            db.execute(f"UPDATE {delivery} SET tenant_id='other'")
        elif fault == "scope":
            reader.tenant = "other"
        elif fault == "oversize":
            db.execute(f"UPDATE {delivery} SET wire_bytes=zeroblob(16385)")
        elif fault == "null":
            db.execute(f"UPDATE {delivery} SET wire_bytes=NULL")
        else:
            db.execute("UPDATE aep.tenants SET authorization_revision=12")
        db.execute("PRAGMA query_only=on")
        with pytest.raises(ValueError, match="knowledge_grant_journal"):
            tail._verify_current_delivery(reader, tenant_id="t", event_id=row["event_id"])
