"""Disposable PostgreSQL transactions. Authentication remains a declared fixture seam."""

import asyncio

import pytest
from psycopg import sql
from tests.fixtures.domain_enrollment import command
from tests.integration.backend.test_domain_enrollment_producer import (
    component_database,
    component_owner,
    snapshot,
)

from ai_support.deployment_control import domain_enrollment_effects as effects
from ai_support.deployment_control.c10_source_footprint import _VISIBLE_SQL
from ai_support.domain_budgets.c10_tail_records import C10Head
from ai_support.domain_budgets.enrollment_records import EnrollmentError

pytestmark = pytest.mark.local_network
DOMAIN = "application_db"


def test_scoped_owner_cannot_mistake_a_hidden_row_for_absence():
    with component_database(DOMAIN) as (db, _), db.connect() as connection:
        binding = db.bindings["application"]
        probe = (
            f"SELECT {_VISIBLE_SQL}, NOT EXISTS (SELECT FROM aep.visibility_test) "
            "FROM pg_catalog.pg_class c WHERE c.oid='aep.visibility_test'::regclass"
        )
        try:
            connection.execute("CREATE TABLE aep.visibility_test (k integer)")
            connection.execute("INSERT INTO aep.visibility_test VALUES (1)")
            connection.execute("ALTER TABLE aep.visibility_test ENABLE ROW LEVEL SECURITY")
            connection.execute("ALTER TABLE aep.visibility_test FORCE ROW LEVEL SECURITY")
            assert connection.execute(probe).fetchone() == (False, True)
            connection.execute(
                sql.SQL(
                    "CREATE POLICY inventory ON aep.visibility_test FOR SELECT TO {} "
                    "USING (session_user={})"
                ).format(
                    sql.Identifier(binding["owner_role"]), sql.Literal(binding["migration_role"])
                )
            )
            assert connection.execute(probe).fetchone() == (True, False)
            connection.execute(
                "CREATE POLICY filtered ON aep.visibility_test AS RESTRICTIVE "
                "FOR SELECT USING (false)"
            )
            assert connection.execute(probe).fetchone() == (False, True)
        finally:
            connection.rollback()
        assert db.observe("SELECT to_regclass('aep.visibility_test')") == [(None,)]


def test_first_enrollment_without_an_import_and_exact_replay(monkeypatch, tmp_path):
    def unexpected_import(*_):
        pytest.fail("empty enrollment attempted historical import authentication")

    with (
        component_database(DOMAIN) as (db, selected),
        component_owner(monkeypatch, db, selected, DOMAIN, tmp_path) as (owner, purpose),
    ):
        monkeypatch.setattr(effects, "_capture", unexpected_import)
        assert snapshot(db, DOMAIN) == ([], [], [])
        raw = command(purpose).canonical_bytes
        receipt = asyncio.run(owner.execute(raw))
        committed = snapshot(db, DOMAIN)
        assert tuple(map(len, committed)) == (1, 1, 1)
        readback = asyncio.run(owner.observe_command(raw))
        head = C10Head(readback.head_bytes).record
        assert head["source_rows"] == head["source_bytes"] == 0
        assert readback.receipt_bytes == receipt and readback.tail_sequence == 1
        assert not readback.qualified_for_runtime
        assert asyncio.run(owner.execute(raw)) == receipt
        assert snapshot(db, DOMAIN) == committed


@pytest.mark.parametrize("fault", ("policy", "expiry", "incomplete"))
def test_final_recheck_failure_rolls_back_all_metadata(monkeypatch, tmp_path, fault):
    with component_database(DOMAIN) as (db, selected):
        with component_owner(monkeypatch, db, selected, DOMAIN, tmp_path) as (owner, purpose):
            persist = effects.current._persist_current
            observed = []

            def after_write(*args):
                receipt = persist(*args)
                observed.append(True)

                def refuse(*_):
                    raise EnrollmentError("domain_enrollment_" + fault)

                if fault == "incomplete":
                    return b"substituted receipt"
                if fault == "policy":
                    monkeypatch.setattr(owner._inventory_policy, "recheck", refuse)
                else:
                    monkeypatch.setattr(effects, "_open_window", refuse)
                return receipt

            monkeypatch.setattr(effects.current, "_persist_current", after_write)
            with pytest.raises(EnrollmentError, match="domain_enrollment_" + fault):
                asyncio.run(owner.execute(command(purpose).canonical_bytes))
            assert observed == [True]
        assert snapshot(db, DOMAIN) == ([], [], [])
