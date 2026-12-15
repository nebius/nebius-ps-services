"""Real PostgreSQL capture over declared historical fixtures, never live issuance."""

import base64
import copy
import uuid
from datetime import timedelta

import pytest
from psycopg import ServerCursor
from tests.fixtures.configuration_accounting import (
    NOW,
    fixture_guard,
    history,
    reader_visibility_fixture,
    seed,
)
from tests.integration.backend.test_configuration_publication_storage import migration
from tests.integration.backend.test_domain_enrollment_forward import (
    OwnedDatabase,
    prepare_predecessor,
)

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import configuration_accounting as product
from ai_support.deployment_control.configuration_inputs import digest

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    # M66 population mechanics: M67 deliberately refuses the still-unimplemented
    # source writers. This fixture neither alters those guards nor qualifies M67.
    with OwnedDatabase(migrate_schemas=False) as value:
        prepare_predecessor(value, "application_db")
        with migration(value) as connection:
            reader_visibility_fixture(connection)
        yield value


def observed(connection, events, *, after_row=None):
    class Cursor(ServerCursor):
        def __next__(self):
            row = super().__next__()
            assert self.itersize == 1 and not self.withhold
            events.append(
                {
                    "rows": self.pgresult.ntuples,
                    "bounded": row["bounded"],
                    "payload_absent": all(row[name] is None for name in product._BLOBS),
                }
            )
            if after_row is not None:
                after_row(row, len(events))
            return row

        def close(self):
            super().close()
            assert self.closed

    connection.server_cursor_factory = Cursor


def snapshot(connection, deployment):
    return tuple(
        connection.execute(
            "SELECT root_ledger_id,policy_sha256,max_tokens,max_calls,max_cost,tokens,calls,cost "
            "FROM aep.configuration_verification_budgets WHERE deployment_id=%s ORDER BY root_ledger_id",
            (deployment,),
        ).fetchall()
    ), tuple(
        connection.execute(
            "SELECT verification_id,record,record_sha256,state,reservation_revision,revoked_at,settled_cost_microunits "
            "FROM aep.configuration_verification_grants WHERE deployment_id=%s ORDER BY verification_id",
            (deployment,),
        ).fetchall()
    )


def test_real_capture_retains_cross_environment_charges_and_closes_cursor(database):
    deployment = "accounting-" + uuid.uuid4().hex
    rows = history(
        ("issued", "held", "claimed", "unknown", "completed"),
        deployment=deployment,
        environments=["env-" + str(i) for i in range(5)],
        revoked=True,
    )
    with migration(database) as connection:
        seed(connection, rows, deployment=deployment)
    events = []
    with migration(database) as connection:
        before = snapshot(connection, deployment)
        observed(connection, events)
        first = product._capture(connection, deployment, lambda: None)
        second = product._capture(connection, deployment, lambda: None)
        assert first == second and snapshot(connection, deployment) == before
        assert connection.execute("SELECT count(*) FROM pg_cursors").fetchone() == (0,)
    (ledger,) = first.record["ledgers"]
    assert ledger["charged_maxima"] == {"tokens": 50, "tool_calls": 5, "cost_microunits": 10}
    assert len(events) == 10 and all(row["rows"] == 1 for row in events)


def test_committed_writer_between_fetches_cannot_mix_statement_history(database):
    deployment = "accounting-" + uuid.uuid4().hex
    rows = history(("issued", "issued"), deployment=deployment)
    with migration(database) as connection:
        seed(connection, rows, deployment=deployment)
    changed = []

    def writer(first, count):
        if count != 1:
            return
        other = next(
            row["verification_id"]
            for row in rows
            if row["verification_id"] != first["verification_id"]
        )
        # Declared adversarial history writer; no product issuance is performed.
        with migration(database) as connection:
            fixture_guard(connection, deployment)
            connection.execute(
                "UPDATE aep.configuration_verification_grants SET revoked_at=%s,"
                "reservation_revision=reservation_revision+1 WHERE verification_id=%s",
                (NOW + timedelta(seconds=25), other),
            )
        changed.append(other)

    events = []
    with migration(database) as connection:
        observed(connection, events, after_row=writer)
        result = product._capture(connection, deployment, lambda: None)
        assert connection.execute("SELECT count(*) FROM pg_cursors").fetchone() == (0,)
        current = connection.execute(
            "SELECT verification_id FROM aep.configuration_verification_grants "
            "WHERE deployment_id=%s AND revoked_at IS NOT NULL",
            (deployment,),
        ).fetchall()
    assert current == [(changed[0],)]
    assert all(row["revoked_at"] is None for row in result.record["ledgers"][0]["grants"])
    assert len(events) == 2 and all(row["rows"] == 1 for row in events)


@pytest.mark.parametrize("fault", ["claim", "identifier"])
def test_sql_bounds_do_not_transport_oversized_variable_fields(database, fault):
    deployment = "accounting-" + uuid.uuid4().hex
    rows = history(("claimed",), deployment=deployment)
    if fault == "claim":
        rows[0]["claim"] = b"x" * (1024**2 + 1)
    else:
        rows[0]["environment"] = "x" * 513
    with migration(database) as connection:
        seed(connection, rows, deployment=deployment)
    events = []
    with migration(database) as connection:
        observed(connection, events)
        with pytest.raises(ValueError):
            product._capture(connection, deployment, lambda: None)
        assert connection.execute("SELECT count(*) FROM pg_cursors").fetchone() == (0,)
    assert events == [{"rows": 1, "bounded": False, "payload_absent": True}]


@pytest.mark.parametrize(
    "fault",
    ["counter", "cap", "completion", "missing-grant", "unknown-revision", "revoked-revision"],
)
def test_persisted_incomplete_or_inconsistent_history_refuses(database, fault):
    deployment = "accounting-" + uuid.uuid4().hex
    rows = history(
        ("unknown" if fault == "unknown-revision" else "completed",),
        deployment=deployment,
        revoked=fault == "revoked-revision",
    )
    if fault == "counter":
        rows[0]["calls"] = 0
    elif fault == "cap":
        rows[0]["max_calls"] += 1
    elif fault == "completion":
        rows[0]["completion_present"] = False
    elif fault in ("unknown-revision", "revoked-revision"):
        rows[0]["reservation_revision"] -= 1
    with migration(database) as connection:
        if fault == "missing-grant":
            fixture_guard(connection, deployment)
            connection.execute(
                "INSERT INTO aep.configuration_verification_budgets "
                "(deployment_id,root_ledger_id,policy_sha256,max_tokens,max_calls,max_cost) "
                "VALUES(%s,%s,%s,0,0,0)",
                (deployment, rows[0]["root"], rows[0]["policy_sha256"]),
            )
        else:
            seed(connection, rows, deployment=deployment)
    with migration(database) as connection:
        before = snapshot(connection, deployment)
        with pytest.raises(ValueError):
            product._capture(connection, deployment, lambda: None)
        assert connection.execute("SELECT count(*) FROM pg_cursors").fetchone() == (0,)
        assert snapshot(connection, deployment) == before


def test_real_row_bound_fetches_only_one_rejecting_lookahead(database):
    deployment = "accounting-" + uuid.uuid4().hex
    rows = history(("issued",) * 1025, deployment=deployment)
    with migration(database) as connection:
        seed(connection, rows, deployment=deployment)
    events = []
    with migration(database) as connection:
        observed(connection, events)
        with pytest.raises(ValueError):
            product._capture(connection, deployment, lambda: None)
        assert connection.execute("SELECT count(*) FROM pg_cursors").fetchone() == (0,)
    assert len(events) == 1025 and all(row["rows"] == 1 for row in events)


def test_repeated_loader_bytes_count_toward_the_real_aggregate_limit(database):
    deployment = "accounting-" + uuid.uuid4().hex
    rows = history(("issued",) * 65, deployment=deployment)
    original = strict_json(rows[0]["original"])
    original["artifacts"]["declared-padding"] = base64.b64encode(b"x" * (768 * 1024)).decode()
    raw = canonical_json(original)
    for row in rows:
        row.update(original=raw, original_sha256=digest(raw))
    with migration(database) as connection:
        seed(connection, rows, deployment=deployment)
    events = []
    with migration(database) as connection:
        observed(connection, events)
        with pytest.raises(ValueError):
            product._capture(connection, deployment, lambda: None)
        assert connection.execute("SELECT count(*) FROM pg_cursors").fetchone() == (0,)
    # Exact original SQL bytes, including the added retained plan/context sources.
    with migration(database) as connection:
        from psycopg.rows import dict_row

        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(product._SQL, (deployment, 1025))
            sizes = [row["source_bytes"] for row in cursor]
    accumulated, expected = 0, 0
    for size in sizes:
        expected += 1
        accumulated += size
        if accumulated > product._MAX_SOURCE_BYTES:
            break
    assert 1 < expected < len(rows)
    assert len(events) == expected and all(row["rows"] == 1 and row["bounded"] for row in events)


def test_real_cursor_closes_after_cancellation_check(database):
    deployment = "accounting-" + uuid.uuid4().hex
    rows = history(deployment=deployment)
    with migration(database) as connection:
        seed(connection, rows, deployment=deployment)
    with migration(database) as connection:
        before = copy.deepcopy(snapshot(connection, deployment))

        def cancelled():
            raise InterruptedError("declared cancellation")

        with pytest.raises(InterruptedError):
            product._capture(connection, deployment, cancelled)
        assert connection.execute("SELECT count(*) FROM pg_cursors").fetchone() == (0,)
        assert snapshot(connection, deployment) == before
