"""Actual HTTP/PG original production with declared predecessor fixtures.

Ordinary M71 creates the base; this contribution is deliberately unnumbered.
Fixture-published registration/source observations are not genuine issuers.
No terminal writer, current project census, installed/runtime or delivery proof.
"""

import copy
import hashlib
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from psycopg import sql
from psycopg.errors import CheckViolation, InsufficientPrivilege
from tests.fixtures.case_notification_original import database_fixture, protocol_fixture
from tests.integration.backend import test_case_intake as intake

from ai_support.cases.notification_original_migration import migrate_case_notification_original
from ai_support.cases.notification_original_records import decode_original
from ai_support.cases.notification_original_schema import verify_case_notification_original
from ai_support.contracts import canonical_json

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    with database_fixture() as value:
        yield value


@pytest.fixture
def protocol(database):
    with protocol_fixture(database) as value:
        yield value


def originals(protocol):
    return protocol.database.observe(
        "SELECT record,canonical_bytes,record_digest FROM aep.case_notification_originals "
        "WHERE tenant_id=%s AND application_project_id=%s ORDER BY case_id",
        (protocol.tenant, protocol.project),
    )


def snapshot(protocol):
    return intake.counts(protocol), [(row[0], bytes(row[1]), row[2]) for row in originals(protocol)]


@pytest.mark.parametrize("source", [None, "case-source"])
def test_actual_authenticated_create_pins_original_and_exact_replay(protocol, source):
    headers = protocol.headers(protocol.session)
    response = intake.create(protocol, source=source, headers=headers)
    assert response.status_code == 202
    receipt = response.json()
    rows = originals(protocol)
    assert len(rows) == 1
    record, raw, digest = rows[0]
    assert decode_original(bytes(raw)) == record
    assert canonical_json(record) == bytes(raw) and hashlib.sha256(raw).hexdigest() == digest
    assert (
        record["case_id"] == receipt["case_id"]
        and record["initial_command_id"] == receipt["command_id"]
    )
    assert record["workflow_binding_id"] == receipt["workflow_binding_id"]
    assert record["policy_id"] == "case-terminal-inbox-v1"
    assert record["destination_id"] == "case-local-inbox-v1"
    assert record["source_binding_id"] == source
    payload, canonical = protocol.database.observe(
        "SELECT record,canonical_bytes FROM aep.command_inputs WHERE tenant_id=%s AND command_id=%s",
        (protocol.tenant, receipt["command_id"]),
    )[0]
    assert record["canonical_input_digest"] == hashlib.sha256(canonical).hexdigest()
    assert record["audience_digest"] == payload["source_context"]["audience_digest"]
    assert (
        record["output_audience_id"] == payload["source_context"]["audience"]["output_audience_id"]
    )
    assert (
        record["audience_command_id"] == receipt["command_id"]
        and record["audience_path"] == "source_context.audience"
    )
    assert (
        "members" not in record and "expires_at" not in record and "delivery_status" not in record
    )
    before = snapshot(protocol)
    assert intake.create(protocol, source=source, headers=headers).json() == receipt
    assert snapshot(protocol) == before
    assert protocol.client.get(response.headers["location"]).json() == receipt
    assert receipt["status"] == "received" and receipt["projection_version"] == 0


def test_captured_audience_is_immutable_after_current_projection_changes(protocol):
    response = intake.create(protocol)
    assert response.status_code == 202
    before = snapshot(protocol)
    intake.prior.refresh_audience(protocol, intake.connections.scoped)
    assert snapshot(protocol) == before
    assert (
        originals(protocol)[0][0]["audience_revision"]
        < protocol.case_records["audience"]["revision"]
    )


def test_scope_direct_sidecar_and_mutation_refuse(protocol):
    response = intake.create(protocol)
    assert response.status_code == 202
    before = snapshot(protocol)
    with protocol.database.connect(runtime=True) as db:
        intake.connections.scoped(db, protocol, project="foreign-project")
        assert db.execute("SELECT count(*) FROM aep.case_notification_originals").fetchone() == (0,)
    with protocol.database.connect(runtime=True) as db:
        intake.connections.scoped(db, protocol)
        with pytest.raises(CheckViolation, match="fresh intake"):
            db.execute(
                "INSERT INTO aep.case_notification_originals SELECT * FROM aep.case_notification_originals WHERE case_id=%s",
                (response.json()["case_id"],),
            )
    for statement in (
        "UPDATE aep.case_notification_originals SET record=record",
        "DELETE FROM aep.case_notification_originals",
        "TRUNCATE aep.case_notification_originals",
    ):
        with protocol.database.connect(runtime=True) as db:
            intake.connections.scoped(db, protocol)
            with pytest.raises(InsufficientPrivilege):
                db.execute(statement)
        with protocol.database.connect() as db:
            intake.connections.scoped(db, protocol)
            # FORCE RLS hides rows from the owner, but the statement truncate
            # guard is independently exercised even without visible rows.
            if statement.startswith("TRUNCATE"):
                with pytest.raises(CheckViolation, match="Immutable"):
                    db.execute(statement)
    assert snapshot(protocol) == before


@contextmanager
def original_fault(protocol, body, *, after=False):
    """Declared negative fixture fault; removed before any next trial."""
    with protocol.database.connect() as db:
        db.execute(
            sql.SQL(
                "CREATE FUNCTION aep.fixture_notification_fault() RETURNS trigger LANGUAGE plpgsql AS {}"
            ).format(sql.Literal(body))
        )
        db.execute(
            sql.SQL(
                "CREATE TRIGGER a_notification_fault {} INSERT ON aep.case_notification_originals FOR EACH ROW EXECUTE FUNCTION aep.fixture_notification_fault()"
            ).format(sql.SQL("AFTER" if after else "BEFORE"))
        )
    try:
        yield
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER a_notification_fault ON aep.case_notification_originals")
            db.execute("DROP FUNCTION aep.fixture_notification_fault()")


@pytest.mark.parametrize("fault", ["missing", "wrong-policy", "wrong-scope"])
def test_deferred_incomplete_or_malformed_original_rolls_back_entire_intake(protocol, fault):
    body = {
        "missing": "BEGIN RETURN NULL; END",
        "wrong-policy": "BEGIN NEW.record=jsonb_set(NEW.record,'{policy_id}',to_jsonb('caller-policy'::text)); RETURN NEW; END",
        "wrong-scope": "BEGIN NEW.application_project_id='foreign-project'; RETURN NEW; END",
    }[fault]
    before = snapshot(protocol)
    with original_fault(protocol, body):
        response = intake.create(protocol)
        assert response.status_code == 500
    assert snapshot(protocol) == before


def test_source_expiry_after_original_insert_rolls_back_every_row(protocol):
    intake.change_record(
        protocol,
        "case_source_grants",
        "audience_grant",
        lambda value: value.update(
            expires_at=(datetime.now(UTC) + timedelta(seconds=2)).isoformat()
        ),
    )
    before = snapshot(protocol)
    with original_fault(protocol, "BEGIN PERFORM pg_sleep(2.2); RETURN NEW; END", after=True):
        response = intake.create(protocol, source="case-source")
        assert response.status_code == 404
    assert snapshot(protocol) == before


def test_current_permission_after_real_tenant_wait_precedes_original_replay(protocol):
    # Reuse the actual current Human owner/lock oracle, including its exact replay
    # refusal. The additional table must retain its original bytes throughout.
    intake.test_current_originating_permission_after_tenant_wait_precedes_replay(protocol)
    assert len(originals(protocol)) == 1


def test_caller_cannot_supply_notification_policy_destination_or_audience(protocol):
    before = snapshot(protocol)
    for field in ("notification_policy", "destination", "output_audience_id"):
        response = protocol.client.post(
            "/v1/cases",
            json={
                "application_project_id": protocol.project,
                "message": "test",
                field: "caller-selected",
            },
            headers=protocol.headers(protocol.session),
        )
        assert response.status_code == 422
    assert snapshot(protocol) == before


@pytest.mark.parametrize(
    "fault",
    [
        "function",
        "trigger",
        "trigger-function-schema",
        "trigger-columns",
        "function-arguments",
        "rls",
        "policy",
        "grant",
        "column-default",
        "extra-index",
    ],
)
def test_independent_catalog_refuses_each_declared_drift(database, fault):
    runtime = database.bindings["application"]["runtime_role"]
    with database.connect() as db:
        verify_case_notification_original(db, runtime)
        if fault == "function":
            db.execute(
                "CREATE OR REPLACE FUNCTION aep.case_notification_immutable() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS 'BEGIN RETURN NEW; END'"
            )
        elif fault == "trigger":
            db.execute(
                "ALTER TABLE aep.case_notification_originals DISABLE TRIGGER notification_insert"
            )
        elif fault == "trigger-function-schema":
            db.execute("CREATE SCHEMA fixture_notification_substitution")
            db.execute(
                "CREATE FUNCTION fixture_notification_substitution.case_notification_guard() RETURNS trigger LANGUAGE plpgsql AS 'BEGIN RETURN NEW; END'"
            )
            db.execute("DROP TRIGGER notification_insert ON aep.case_notification_originals")
            db.execute(
                "CREATE TRIGGER notification_insert BEFORE INSERT ON aep.case_notification_originals FOR EACH ROW EXECUTE FUNCTION fixture_notification_substitution.case_notification_guard()"
            )
        elif fault == "trigger-columns":
            db.execute("DROP TRIGGER notification_immutable ON aep.case_notification_originals")
            db.execute(
                "CREATE TRIGGER notification_immutable BEFORE UPDATE OF record OR DELETE ON aep.case_notification_originals FOR EACH ROW EXECUTE FUNCTION aep.case_notification_immutable()"
            )
        elif fault == "function-arguments":
            db.execute("DROP FUNCTION aep.case_notification_flat_bytes(jsonb)")
            from ai_support.cases.notification_original_sql import FLAT_BODY

            db.execute(
                sql.SQL(
                    "CREATE FUNCTION aep.case_notification_flat_bytes(replacement jsonb) RETURNS bytea LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS {}"
                ).format(sql.Literal(FLAT_BODY))
            )
            db.execute("REVOKE ALL ON FUNCTION aep.case_notification_flat_bytes(jsonb) FROM PUBLIC")
            db.execute(
                sql.SQL(
                    "GRANT EXECUTE ON FUNCTION aep.case_notification_flat_bytes(jsonb) TO {}"
                ).format(sql.Identifier(runtime))
            )
        elif fault == "rls":
            db.execute("ALTER TABLE aep.case_notification_originals NO FORCE ROW LEVEL SECURITY")
        elif fault == "policy":
            db.execute("DROP POLICY notification_insert ON aep.case_notification_originals")
        elif fault == "grant":
            db.execute(
                sql.SQL("GRANT UPDATE ON aep.case_notification_originals TO {}").format(
                    sql.Identifier(runtime)
                )
            )
        elif fault == "column-default":
            db.execute(
                "ALTER TABLE aep.case_notification_originals ALTER COLUMN generation SET DEFAULT 1"
            )
        else:
            db.execute(
                "CREATE INDEX fixture_notification_extra ON aep.case_notification_originals(case_id)"
            )
        with pytest.raises(ValueError, match="^Case notification original schema unavailable$"):
            verify_case_notification_original(db, runtime)
        with pytest.raises(ValueError, match="^Case notification original schema unavailable$"):
            migrate_case_notification_original(db, runtime)
        db.rollback()


def test_exact_migration_replay_and_flat_encoding_parity(database):
    runtime = database.bindings["application"]["runtime_role"]
    with database.connect() as db:
        migrate_case_notification_original(db, runtime)
        verify_case_notification_original(db, runtime)
        for value in (
            {"a": None, "b": 1},
            {"x": 'quote" slash/ slash\\ newline\n', "n": 2**53 - 1},
            {"s": "é𝄞\u2028", "n": -9007199254740991},
        ):
            from psycopg.types.json import Jsonb

            raw = db.execute(
                "SELECT aep.case_notification_flat_bytes(%s)", (Jsonb(copy.deepcopy(value)),)
            ).fetchone()[0]
            assert bytes(raw) == canonical_json(value)
