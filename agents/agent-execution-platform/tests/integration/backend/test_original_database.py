"""SQL boundary checks over actual TLS PostgreSQL; synthetic payloads are setup.

These cases do not prove the complete original-authority issuer workflow. Real
server faults, old schema restoration and protocol loss are declared per case.
Run with --assert=plain so credentials cannot enter assertion introspection.
"""

from __future__ import annotations

import copy
import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from tests.fixtures.foundation import protected_file
from tests.fixtures.installation_database import (
    CommitReplyProxy,
    TLSDatabaseFixture,
    observed_database_children,
    synthetic_payload,
)
from tests.fixtures.installation_schema import synthetic_application_context
from tests.fixtures.lifecycle_identity import Issuer
from tests.fixtures.local_journal import JournalWorld, expires

from ai_support.contracts import canonical_json
from ai_support.db.installation_schema import create_schema, lock_schema
from ai_support.db.migrate import migrate
from ai_support.deployment_control import installation_database_child
from ai_support.deployment_control.installation_database_io import DatabaseChildOwner
from ai_support.local_operators.common import PlatformPrimitives
from ai_support.local_operators.inputs import RuntimeScope
from ai_support.local_operators.installation import lock_platform, read_platform
from ai_support.local_operators.installation_migration import migrate_original_database
from ai_support.local_operators.journal import digest

pytestmark = pytest.mark.local_network


@pytest.fixture
def database(monkeypatch, record_property):
    record_property(
        "database_child_product_origin", str(Path(installation_database_child.__file__).resolve())
    )
    with (
        observed_database_children(monkeypatch),
        TLSDatabaseFixture(migrate_schemas=False) as trial,
    ):
        yield trial


def prepare_schema(database, payload):
    # Declared SQL-component prerequisite: synthetic provenance, no issuer or
    # authenticated release claim. The anchor trial begins after this setup.
    with database.connect() as connection:
        lock_schema(connection)
        create_schema(connection, payload, synthetic_application_context(payload))


def prepared_payload(database):
    payload = synthetic_payload(database)
    prepare_schema(database, payload)
    return payload


def invoke(database, tmp_path, mode, payload, *, password=None, ca=None, cancel=None):
    root = tmp_path / ("sql-" + uuid.uuid4().hex)
    root.mkdir(mode=0o700)
    owner = DatabaseChildOwner(root)
    try:
        result = owner.run(
            mode,
            payload,
            database.credential_files[
                database.bindings["application"]["migration_secret_ref"]
            ].read_bytes()
            if password is None
            else password,
            database.ca_file.read_bytes() if ca is None else ca,
            time.monotonic() + 20,
            cancel or threading.Event(),
        )
        assert result.local_quiescent and owner.close()
        assert list(root.iterdir()) == []
        return result
    finally:
        assert owner.close()


def pair(database, payload):
    identity = payload["origin"]["identity"]
    key = identity["deployment_id"], identity["environment_id"]
    return (
        database.observe(
            "SELECT recovery_generation,completed_enrollment,epoch,sequence,head_sha256,original_installation FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s",
            key,
        ),
        database.observe(
            "SELECT recovery_generation,record FROM aep.local_journal_pins WHERE deployment_id=%s AND environment_id=%s",
            key,
        ),
    )


def test_real_binary_child_atomic_pair_and_independent_observation(database, tmp_path):
    payload = prepared_payload(database)
    assert pair(database, payload) == ([], [])
    assert invoke(database, tmp_path, "preflight", payload).state == "absent"
    observed = invoke(database, tmp_path, "create", payload)
    assert observed.state == "present" and observed.implementation == "binary"
    assert 180000 <= observed.libpq_version < 190000
    anchor, pin = pair(database, payload)
    assert anchor == [
        (
            payload["origin"]["identity"]["recovery_generation"],
            False,
            0,
            0,
            "0" * 64,
            payload["origin"],
        )
    ]
    assert pin == [(payload["origin"]["identity"]["recovery_generation"], payload["pin_record"])]
    assert invoke(database, tmp_path, "observe", payload).state == "present"
    assert invoke(database, tmp_path, "preflight", payload).state == "unresolved"
    assert invoke(database, tmp_path, "create", payload).state == "unresolved"
    assert pair(database, payload) == (anchor, pin)


def test_real_trigger_failure_rolls_back_both_inserts(database, tmp_path):
    payload = prepared_payload(database)
    with database.connect() as connection:
        connection.execute(
            "CREATE FUNCTION aep.fixture_reject_pin() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'declared fixture rollback'; END $$"
        )
        connection.execute(
            "CREATE TRIGGER fixture_reject_pin BEFORE INSERT ON aep.local_journal_pins FOR EACH ROW EXECUTE FUNCTION aep.fixture_reject_pin()"
        )
    assert invoke(database, tmp_path, "create", payload).state == "unresolved"
    assert pair(database, payload) == ([], [])


def test_two_real_create_children_have_one_atomic_winner(database, tmp_path):
    payload = prepared_payload(database)
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(
            workers.map(lambda _: invoke(database, tmp_path, "create", payload), range(2))
        )
    assert sorted(result.state for result in results) == ["present", "unresolved"]
    assert [len(rows) for rows in pair(database, payload)] == [1, 1]


@pytest.mark.parametrize(
    "fault", ["password", "foreign_ca", "wrong_role", "wrong_database", "runtime_password"]
)
def test_transport_and_restricted_identity_refusals_leave_no_pair(database, tmp_path, fault):
    payload = prepared_payload(database)
    options = {}
    if fault == "password":
        options["password"] = b"synthetic-wrong-password"
    elif fault == "foreign_ca":
        with TemporaryDirectory(prefix="foreign-ca-", dir=tmp_path) as directory:
            options["ca"] = Issuer(Path(directory)).path.read_bytes()
        payload["target"]["ca_sha256"] = digest(options["ca"])
    elif fault == "wrong_role":
        payload["binding"]["migration_role"] = "different_migration"
    elif fault == "wrong_database":
        payload["binding"]["database_name"] = "knowledge_db"
    else:
        options["password"] = database.credential_files[
            database.bindings["application"]["runtime_secret_ref"]
        ].read_bytes()
    payload["origin"]["binding_sha256"] = digest(canonical_json(payload["binding"]))
    assert invoke(database, tmp_path, "create", payload, **options).state == "unresolved"
    assert pair(database, payload) == ([], [])


def test_hostile_pg_environment_and_default_client_identity_are_ignored(
    database, tmp_path, monkeypatch
):
    payload = prepared_payload(database)
    for name, value in {
        "PGHOST": "invalid.example",
        "PGPORT": "1",
        "PGDATABASE": "postgres",
        "PGUSER": "fixture_admin",
        "PGPASSWORD": "synthetic-wrong-password",
        "PGSERVICE": "foreign",
        "PGSERVICEFILE": str(tmp_path / "foreign-service"),
        "PGPASSFILE": str(tmp_path / "foreign-pass"),
        "PGSSLCERT": str(tmp_path / "client.crt"),
        "PGSSLKEY": str(tmp_path / "client.key"),
        "PGSSLMODE": "disable",
        "PGOPTIONS": "-c search_path=public",
        "PSYCOPG_IMPL": "python",
        "PGSYSCONFDIR": str(tmp_path),
    }.items():
        monkeypatch.setenv(name, value)
    with ExitStack() as cleanup:
        for name, value in (
            ("foreign-service", b"[foreign]\nhost=invalid.example\n"),
            ("foreign-pass", b"*:*:*:*:synthetic-wrong-password\n"),
        ):
            path = tmp_path / name
            protected_file(path, value)
            cleanup.callback(path.unlink)
        # No valid client private key exists; explicit sslcertmode=disable must win.
        assert invoke(database, tmp_path, "create", payload).state == "present"
        assert [len(rows) for rows in pair(database, payload)] == [1, 1]


def test_cancel_blocked_real_child_joins_and_rolls_back(database, tmp_path):
    payload, cancel = prepared_payload(database), threading.Event()
    key = tuple(payload["origin"]["identity"][name] for name in ("deployment_id", "environment_id"))
    with database.connect() as blocker:
        lock_platform(blocker, key)
        with ThreadPoolExecutor(max_workers=1) as worker:
            future = worker.submit(invoke, database, tmp_path, "create", payload, cancel=cancel)
            deadline = time.monotonic() + 8
            while not database.observe(
                "SELECT pid FROM pg_stat_activity WHERE application_name='aep-original-database' AND wait_event='advisory'"
            ):
                assert time.monotonic() < deadline
                time.sleep(0.05)
            cancel.set()
            assert future.result(8).state == "unresolved"
    assert pair(database, payload) == ([], [])
    assert not database.observe(
        "SELECT pid FROM pg_stat_activity WHERE application_name='aep-original-database'"
    )


def test_declared_lost_commit_reply_has_actual_pair_and_no_second_insert(database, tmp_path):
    with CommitReplyProxy(database) as proxy:
        payload = synthetic_payload(database)
        payload["target"] = {**payload["target"], "port": proxy.port}
        payload["origin"]["target"] = payload["target"]
        payload["schema"]["origin"]["database_origin_sha256"] = digest(
            canonical_json(payload["origin"])
        )
        prepare_schema(database, payload)
        assert invoke(database, tmp_path, "create", payload).state == "unresolved"
        assert proxy.committed.is_set() and proxy.matched_commits == proxy.dropped == 1
        anchor, pin = pair(database, payload)
        assert len(anchor) == len(pin) == 1
        assert invoke(database, tmp_path, "observe", payload).state == "present"
        assert proxy.matched_commits == 1


@pytest.mark.parametrize(
    "fault", ["missing_pair", "anchor_only", "legacy_anchor", "changed_origin"]
)
def test_declared_restore_or_foreign_rows_are_never_adopted(database, tmp_path, fault):
    payload = prepared_payload(database)
    assert invoke(database, tmp_path, "create", payload).state == "present"
    identity = payload["origin"]["identity"]
    key = identity["deployment_id"], identity["environment_id"]
    # Explicit administrator restore fault, not a product recovery transition.
    with psycopg.connect(
        **{**conninfo_to_dict(database.admin_url), "dbname": "application_db"}
    ) as connection:
        connection.execute("SET session_replication_role=replica")
        if fault in {"missing_pair", "anchor_only"}:
            connection.execute(
                "DELETE FROM aep.local_journal_pins WHERE deployment_id=%s AND environment_id=%s",
                key,
            )
        if fault == "missing_pair":
            connection.execute(
                "DELETE FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s", key
            )
        elif fault == "legacy_anchor":
            connection.execute(
                "UPDATE aep.local_platforms SET original_installation=NULL WHERE deployment_id=%s AND environment_id=%s",
                key,
            )
        elif fault == "changed_origin":
            altered = copy.deepcopy(payload["origin"])
            altered["operation_id"] = "foreign-operation"
            connection.execute(
                "UPDATE aep.local_platforms SET original_installation=%s WHERE deployment_id=%s AND environment_id=%s",
                (Jsonb(altered), *key),
            )
    before = pair(database, payload)
    assert invoke(database, tmp_path, "observe", payload).state == "unresolved"
    assert pair(database, payload) == before


def test_progressed_original_is_observed_without_counter_reset(database, tmp_path):
    payload = prepared_payload(database)
    assert invoke(database, tmp_path, "create", payload).state == "present"
    identity = payload["origin"]["identity"]
    # Declared synthetic journal setup, not authentication or enrollment proof.
    # Reuse the canonical audit -> outbox -> head transition with every guard on.
    journal = PlatformPrimitives()
    journal.scope = RuntimeScope(
        **identity,
        profile_sha256=payload["origin"]["profile_sha256"],
        namespace=payload["origin"]["installation"]["namespace"],
    )
    with database.connect() as connection:
        connection.row_factory = dict_row
        lock_platform(connection, journal.scope.key())
        anchor = read_platform(connection, journal.scope.key(), for_update=True)
        journal._actor = connection.execute("SELECT session_user AS actor").fetchone()["actor"]
        journal._event(
            connection, anchor, "factor.result", "synthetic-progressed-journal", outcome="denied"
        )
    before = pair(database, payload)
    assert before[0][0][3] == 1 and before[0][0][4] != "0" * 64
    assert before[0][0][1] is False and before[0][0][-1] == payload["origin"]
    assert invoke(database, tmp_path, "observe", payload).state == "present"
    assert pair(database, payload) == before


def predecessor(database):
    """Declared populated M52 restoration; no native upgrade claim from a mock."""
    binding = database.bindings["application"]
    ledger = sql.Identifier("aep", binding["migration_ledger"].split(".")[-1])
    with database.connect() as connection:
        connection.execute("DROP TRIGGER original_installation ON aep.local_platforms")
        connection.execute("DROP TRIGGER original_installation ON aep.local_journal_pins")
        connection.execute("DROP FUNCTION aep.local_original_guard()")
        connection.execute("DROP FUNCTION aep.local_original_origin(jsonb,text,text,text)")
        connection.execute("ALTER TABLE aep.local_platforms DROP COLUMN original_installation")
        connection.execute(sql.SQL("DELETE FROM {} WHERE version=53").format(ledger))
        connection.execute(
            "INSERT INTO aep.local_platforms(deployment_id,environment_id,recovery_generation,head_sha256) VALUES('old','old','old',%s)",
            ("0" * 64,),
        )
    return ledger, binding["runtime_role"]


def test_populated_m53_upgrade_and_transaction_rollback(database):
    migrate(database.migration_urls, database.bindings)
    ledger, runtime = predecessor(database)
    with pytest.raises(RuntimeError, match="declared rollback"), database.connect() as connection:
        migrate_original_database(connection, ledger, runtime)
        raise RuntimeError("declared rollback")
    assert (
        database.observe(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='aep' AND table_name='local_platforms' AND column_name='original_installation'"
        )
        == []
    )
    with database.connect() as connection:
        migrate_original_database(connection, ledger, runtime)
    assert database.observe(
        "SELECT recovery_generation,original_installation FROM aep.local_platforms WHERE deployment_id='old' AND environment_id='old'"
    ) == [("old", None)]
    with database.connect() as connection:
        migrate_original_database(connection, ledger, runtime)
    assert database.observe(
        sql.SQL("SELECT version FROM {} WHERE version=53").format(ledger).as_string()
    ) == [(53,)]


def test_runtime_can_read_but_cannot_change_original_provenance(database, tmp_path):
    payload = prepared_payload(database)
    assert invoke(database, tmp_path, "create", payload).state == "present"
    with database.connect(runtime=True) as connection:
        assert connection.execute(
            "SELECT original_installation FROM aep.local_platforms"
        ).fetchall() == [(payload["origin"],)]
    for statement in (
        "UPDATE aep.local_platforms SET original_installation=NULL",
        "DELETE FROM aep.local_platforms",
    ):
        with pytest.raises(psycopg.Error), database.connect(runtime=True) as connection:
            connection.execute(statement)
    assert pair(database, payload)[0][0][-1] == payload["origin"]


def test_m53_runtime_domain_pool_publish_and_reconcile_remain_usable(database, tmp_path):
    migrate(database.migration_urls, database.bindings)
    # Existing JournalWorld is explicitly a component regression with a protocol
    # storage double. It does not stand in for the full producer fixture below.
    world = JournalWorld(database, tmp_path)
    try:
        world.attach()
        world.base.prepare()
        result = world.publish()
        assert result.state == "verified" and result.local_quiescent
        world.peer.drop_kind = "head"
        lost = world.publish()
        assert lost.state == "unknown" and lost.local_quiescent
        receipt = world.run(world.runtime.reconcile_publication(lost.operation_id, expires()))
        assert receipt.state == "verified" and receipt.local_quiescent
        assert json.loads(receipt.receipt)["sequence"] == 2
        assert world.attach().values()["sequence"] == 2
    finally:
        world.close()


@pytest.mark.parametrize("mutation", ["null", "different", "delete"])
def test_owner_cannot_rewrite_or_delete_committed_original(database, tmp_path, mutation):
    payload = prepared_payload(database)
    assert invoke(database, tmp_path, "create", payload).state == "present"
    before = pair(database, payload)
    identity = payload["origin"]["identity"]
    key = identity["deployment_id"], identity["environment_id"]
    with pytest.raises(psycopg.Error), database.connect() as connection:
        if mutation == "delete":
            connection.execute(
                "DELETE FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s", key
            )
        else:
            origin = copy.deepcopy(payload["origin"])
            origin["operation_id"] = "contradictory-original"
            connection.execute(
                "UPDATE aep.local_platforms SET original_installation=%s WHERE deployment_id=%s AND environment_id=%s",
                (None if mutation == "null" else Jsonb(origin), *key),
            )
    assert pair(database, payload) == before
