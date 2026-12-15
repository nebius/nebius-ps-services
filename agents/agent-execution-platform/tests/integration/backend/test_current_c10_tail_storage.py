"""M71 reader/lease SQL mechanics; synthetic enrollment is never issuer proof."""

from dataclasses import replace
from types import SimpleNamespace

import psycopg
import pytest
from tests.fixtures.current_source_registration import current_database, source_lease
from tests.fixtures.domain_enrollment import authority
from tests.integration.backend.test_c10_tail_storage import empty_plan, persist

from ai_support.deployment_control import c10_source_guard as guard
from ai_support.domain_budgets import c10_tail_storage as storage

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    with current_database() as selected:
        yield selected


def synthetic_authority(monkeypatch, owner):
    purpose = SimpleNamespace(_owner=owner, record=authority(), recheck=owner._local)
    monkeypatch.setattr(storage, "_load", lambda _: purpose)


def test_current_reader_round_trip_preserves_full_bytes_and_lost_reply(database, monkeypatch):
    selected, projection = database
    with source_lease(monkeypatch, selected, projection) as (connection, owner, lease):
        synthetic_authority(monkeypatch, owner)
        assert storage._read_current(owner, lease) == storage._StoredC10(None, (), ())
        plan = empty_plan(owner, lease)
        assert persist(owner, lease, plan) == plan.receipt
        expected = storage._StoredC10(plan.head, (plan.operation_or_none,), plan.appended_tails)
        assert storage._read_current(owner, lease) == expected
        assert persist(owner, lease, plan) == plan.receipt
        assert storage._read_current(owner, lease) == expected
        assert connection.execute(
            "SELECT count(*) FROM aep.domain_enrollment_operations"
        ).fetchone() == (1,)
    assert selected.observe("SELECT count(*) FROM aep.domain_enrollment_head") == [(0,)]


@pytest.mark.parametrize("fault", ["cancel", "deadline", "transaction", "connection"])
def test_current_reader_refuses_lost_custody_before_tail_read(database, monkeypatch, fault):
    selected, projection = database
    with source_lease(monkeypatch, selected, projection) as (connection, owner, lease):
        synthetic_authority(monkeypatch, owner)
        if fault == "cancel":
            owner._cancel.set()
        elif fault == "deadline":
            lease = replace(lease, deadline=0)
            owner._current_source_lease = lease
        elif fault == "transaction":
            connection.rollback()
            connection.execute("SELECT 1")
        else:
            with psycopg.connect(selected.migration_urls["application_db"]) as foreign:
                foreign.execute("SELECT 1")
                owner._opened_connection = owner._current_source_connection = foreign
                with pytest.raises(ValueError, match="stale"):
                    storage._read_current(owner, lease)
            return
        with pytest.raises((ValueError, RuntimeError)):
            storage._read_current(owner, lease)


@pytest.mark.parametrize(
    "statement",
    [
        "ALTER TABLE aep.domain_enrollment_tail NO FORCE ROW LEVEL SECURITY",
        "ALTER FUNCTION aep.ordinary_source_record_guard() SECURITY DEFINER",
        "ALTER TABLE aep.domain_enrollment_operations DISABLE TRIGGER ordinary_source_insert",
    ],
)
def test_current_reader_rechecks_catalog_without_repair(database, monkeypatch, statement):
    selected, projection = database
    with source_lease(monkeypatch, selected, projection) as (connection, owner, lease):
        synthetic_authority(monkeypatch, owner)
        connection.execute(statement)
        with pytest.raises(ValueError):
            storage._read_current(owner, lease)
        # Repetition must still refuse; the reader cannot repair its input.
        with pytest.raises(ValueError):
            storage._read_current(owner, lease)


def test_current_reader_keeps_runtime_permissions_closed(database, monkeypatch):
    selected, projection = database
    with source_lease(monkeypatch, selected, projection) as (connection, owner, lease):
        runtime = selected.bindings["application"]["runtime_role"]
        for relation in (
            "domain_enrollment_head",
            "domain_enrollment_operations",
            "domain_enrollment_tail",
        ):
            assert connection.execute(
                "SELECT has_table_privilege(%s,%s,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')",
                (runtime, "aep." + relation),
            ).fetchone() == (False,)
        guard._assert_current(owner, lease)
