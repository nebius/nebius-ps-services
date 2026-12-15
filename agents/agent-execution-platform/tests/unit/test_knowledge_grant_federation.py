"""A provider disablement is an irreversible fence for a pending Knowledge attempt."""

import hashlib
import json
from types import SimpleNamespace

import pytest

from ai_support.access.knowledge_grant_tail import _project_current_delivery
from ai_support.knowledge import grant_admission_sql as sql
from ai_support.knowledge.grant_admission_records import parse_delivery
from ai_support.knowledge.grant_receiver import _applies

EVENT = "a" * 32


def checksum(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class Database:
    def __init__(self):
        self.audit = dict(
            tenant_id="t",
            event_id=EVENT,
            actor_id="actor",
            operation="disable_federation",
            outcome="succeeded",
            resource_id="provider",
            revision=4,
            changed_permissions=[],
            occurred_at="2026-12-10T01:01:01+01:00",
        )
        self.outbox = self.audit.copy()
        self.meta = dict(
            previous_tenant_authorization_revision=10, tenant_authorization_revision=11
        )
        self.disabled = dict(
            tenant_id="t",
            event_id=EVENT,
            identity_provider_id="provider",
            revision=4,
            previous_candidate_revision=3,
            principal_id="actor",
            previous_digest="b" * 64,
            disabled_digest="d" * 64,
            authorization_before=10,
            authorization_after=11,
        )
        self.rows = 1
        self.current = 11

    def execute(self, statement, args):
        assert statement.lstrip().startswith("SELECT")
        if "FROM aep.tenants" in statement:
            assert args == ("t",)
            return SimpleNamespace(fetchall=lambda: [(self.current,)])
        assert "aep.federation_disablements" in statement
        assert "aep.federation_audit" in statement and "aep.federation_outbox" in statement
        assert "session_hash" not in statement and "previous_runtime" not in statement
        assert args == ("t", EVENT) * 3
        return SimpleNamespace(
            fetchall=lambda: (
                [("federation", None, self.audit, self.meta, self.outbox, self.disabled)]
                * self.rows
            )
        )


def project(db):
    return parse_delivery(_project_current_delivery(db, tenant_id="t", event_id=EVENT))


@pytest.mark.parametrize(
    "fault", ["missing-outbox", "foreign-outbox", "foreign-denial", "foreign-metadata"]
)
def test_incomplete_tenant_original_cannot_hide_event_collision(fault):
    """Exercise the actual join and filtering logic on local relational inputs."""
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("ATTACH DATABASE ':memory:' AS aep")
        for name in ("audit", "outbox", "denials"):
            db.execute(
                f"CREATE TABLE aep.access_{name} (tenant_id,application_project_id,event_id,record,metadata)"
            )
            db.execute(
                f"CREATE TABLE aep.tenant_access_{name} (tenant_id,event_id,group_id,user_id,record,metadata)"
            )
        for name in ("audit", "outbox"):
            db.execute(
                f"CREATE TABLE aep.federation_{name} (tenant_id,event_id,identity_provider_id,revision,record)"
            )
            db.execute(
                f"INSERT INTO aep.federation_{name} VALUES ('t',?,'provider',4,'{{}}')", (EVENT,)
            )
        db.execute("""CREATE TABLE aep.federation_disablements
              (tenant_id,event_id,identity_provider_id,revision,authorization_before,authorization_after,
               principal_id,previous_candidate_revision,previous_digest,disabled_digest)""")
        db.execute(
            "INSERT INTO aep.federation_disablements VALUES ('t',?,'provider',4,10,11,'actor',3,'b','d')",
            (EVENT,),
        )

        def execute(query, args):
            return db.execute(
                query.replace("%s", "?").replace("jsonb_build_object", "json_object"), args
            )

        reader = SimpleNamespace(execute=execute)
        assert sql._journal_originals(reader, "t", EVENT)[0] == "federation"
        metadata = json.dumps(
            dict(group_id="elsewhere" if fault == "foreign-metadata" else "g", affected_user_id="u")
        )
        db.execute(
            "INSERT INTO aep.tenant_access_audit VALUES ('t',?,'g','u','{}',?)", (EVENT, metadata)
        )
        if fault != "missing-outbox":
            db.execute(
                "INSERT INTO aep.tenant_access_outbox VALUES ('t',?,?,'u','{}',NULL)",
                (EVENT, "foreign" if fault == "foreign-outbox" else "g"),
            )
        if fault == "foreign-denial":
            db.execute(
                "INSERT INTO aep.tenant_access_denials VALUES ('t',?,'foreign','u','{}',NULL)",
                (EVENT,),
            )
        with pytest.raises(ValueError):
            sql._journal_originals(reader, "t", EVENT)
        db.execute("DELETE FROM aep.federation_disablements")
        with pytest.raises(ValueError):
            sql._journal_originals(reader, "t", EVENT)


def test_disablement_fences_all_pending_grants_without_exporting_session_facts():
    db = Database()
    delivery = project(db)
    assert delivery == dict(
        schema_version=1,
        family="tenant",
        tenant_id="t",
        application_project_id=None,
        event_id=EVENT,
        effect="fence_tenant",
        affected_user_id=None,
        **db.meta,
        audit_sha256=checksum(db.audit),
        metadata_sha256=checksum(db.meta),
        outbox_sha256=checksum(db.outbox),
        denial_sha256=checksum(db.disabled),
        suspension_receipt_id=None,
        suspension_receipt_sha256=None,
        recorded_at="2026-12-10T00:01:01.000000Z",
    )
    assert _applies(delivery, {"application_project_id": "any", "actor_user_id": "another"})
    db.current = 17
    sql._delivery_original(db, delivery)
    with pytest.raises(ValueError):
        project(db)


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "collision",
        "wrong-actor",
        "missing",
        "provider",
        "revision",
        "metadata",
        "operation",
        "time",
        "digest",
        "outbox",
        "boolean",
        "extra",
        "stale",
    ],
)
def test_incomplete_or_mixed_originals_refuse(fault):
    db = Database()
    if fault == "none":
        db.rows = 0
    if fault == "collision":
        db.rows = 2
    if fault == "wrong-actor":
        db.disabled["principal_id"] = "other"
    if fault == "missing":
        db.disabled = None
    if fault == "provider":
        db.disabled["identity_provider_id"] = "other"
    if fault == "revision":
        db.disabled["previous_candidate_revision"] = 1
    if fault == "metadata":
        db.meta["previous_tenant_authorization_revision"] = 9
    if fault == "operation":
        db.audit["operation"] = db.outbox["operation"] = "activate_federation"
    if fault == "time":
        db.audit["occurred_at"] = db.outbox["occurred_at"] = "2026-12-10"
    if fault == "digest":
        db.disabled["disabled_digest"] = "garbage"
    if fault == "outbox":
        db.outbox["actor_id"] = "another"
    if fault == "boolean":
        db.disabled["revision"] = True
    if fault == "extra":
        db.disabled["secret_field"] = "x"
    if fault == "stale":
        db.current = 12
    with pytest.raises(ValueError):
        project(db)


@pytest.mark.parametrize(
    "field",
    [
        "effect",
        "family",
        "affected_user_id",
        "audit_sha256",
        "metadata_sha256",
        "denial_sha256",
        "outbox_sha256",
        "recorded_at",
        "tenant_authorization_revision",
    ],
)
def test_retained_projection_cannot_be_downgraded(field):
    db = Database()
    delivery = project(db)
    delivery[field] = "retain" if field == "effect" else "altered"
    with pytest.raises(ValueError):
        sql._delivery_original(db, delivery)
