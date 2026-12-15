"""Protected SQL component mechanics with declared synthetic C10/Case setup.

The existing product precursor migrations and credential ceremony run unchanged.
A test-only definer wrapper invokes the private helper; it is not the future seal
entry, genuine Pod enrollment, ordinary installation or terminal workflow proof.
"""

import copy
import hashlib
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from tests.integration.backend import test_case_command_loader as loader
from tests.integration.backend import test_case_initial_application as initial
from tests.integration.backend import test_case_message_application as message
from tests.integration.backend import test_task_graphs as graph
from tests.integration.test_worker_registration import revoke

from ai_support.cases import terminal_census_schema as schema
from ai_support.cases import terminal_census_sql as census
from ai_support.cases.terminal_census_migration import migrate_case_terminal_census
from ai_support.contracts import canonical_json
from ai_support.deployment_control.worker_seal_purpose_migration import migrate_case_worker_seal

pytestmark = pytest.mark.local_network


def arguments(database):
    return dict(
        deployment_id=database.service["deployment_id"],
        environment_id=database.service["environment_id"],
    )


def evidence(name, value):
    directory = os.environ.get("AEP_CASE_EVIDENCE")
    if directory:
        path = Path(directory) / name
        assert not path.exists()
        path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


@pytest.fixture(scope="module")
def predecessor():
    generator = loader.database.__wrapped__()
    database = next(generator)
    try:
        with database.connect() as connection:
            connection.execute("SET LOCAL search_path=pg_catalog")
            migrate_case_worker_seal(connection, database.bindings["application"]["runtime_role"])
        yield database
    finally:
        generator.close()


def test_independent_predecessor_reference_and_unqualified_pin_refusal(predecessor, monkeypatch):
    """Reference preparation only: no migration-under-test output is adopted."""
    with predecessor.connect() as connection:
        before = schema.observe_catalog(
            connection,
            predecessor.bindings,
            predecessor.service,
            **arguments(predecessor),
            successor=False,
        )
        assert connection.execute(
            "SELECT to_regprocedure('aep.assert_case_terminal_census(text,text,text,timestamptz,timestamptz)')"
        ).fetchone() == (None,)
        evidence(
            "census-predecessor.json",
            dict(
                fingerprint=schema.fingerprint(before),
                relations=[row[0] for row in before["relations"]],
                catalog=before,
                declaration="Existing source-owned M71, mutation seal, initial/message/loader SQL and seal-purpose contributions only; no census delta",
            ),
        )
        assert schema.fingerprint(before) == schema.PREDECESSOR_SHA256
        monkeypatch.setattr(schema, "PREDECESSOR_SHA256", "0" * 64)
        with pytest.raises(ValueError, match="census catalog"):
            migrate_case_terminal_census(
                connection, predecessor.bindings, predecessor.service, **arguments(predecessor)
            )
        assert (
            schema.observe_catalog(
                connection,
                predecessor.bindings,
                predecessor.service,
                **arguments(predecessor),
                successor=False,
            )
            == before
        )


def test_independent_successor_reference_has_only_one_function_and_two_select_policies(predecessor):
    """Declare DDL independently; never call the migration under qualification."""
    with predecessor.connect() as connection:
        domain = predecessor.bindings["application"]
        before = schema.observe_catalog(
            connection,
            predecessor.bindings,
            predecessor.service,
            **arguments(predecessor),
            successor=False,
        )
        assert schema.fingerprint(before) == schema.PREDECESSOR_SHA256
        connection.execute(
            sql.SQL(
                "CREATE FUNCTION aep.assert_case_terminal_census({}) RETURNS void LANGUAGE plpgsql "
                "VOLATILE SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS {}"
            ).format(
                sql.SQL(census.ARGUMENTS),
                sql.Literal(schema.function_body(connection, domain, predecessor.service)),
            )
        )
        connection.execute(
            "REVOKE ALL ON FUNCTION aep.assert_case_terminal_census(text,text,text,timestamptz,timestamptz) FROM PUBLIC"
        )
        for name in ("task_graph_contexts", "task_graph_revisions"):
            connection.execute(
                sql.SQL(
                    "CREATE POLICY case_terminal_census_scope ON aep.{} AS PERMISSIVE FOR SELECT TO {} "
                    "USING (SESSION_USER={}::name AND CURRENT_USER={}::name AND "
                    "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
                    "application_project_id=nullif(current_setting('aep.project_id',true),''))"
                ).format(
                    sql.Identifier(name),
                    sql.Identifier(domain["owner_role"]),
                    sql.Literal(predecessor.service["case_command_control_role"]),
                    sql.Literal(domain["owner_role"]),
                )
            )
        after = schema.observe_catalog(
            connection,
            predecessor.bindings,
            predecessor.service,
            **arguments(predecessor),
            successor=True,
        )
        retained = copy.deepcopy(after)
        retained["functions"] = [
            row for row in retained["functions"] if row[0] != "assert_case_terminal_census"
        ]
        retained["function_grants"] = [
            row for row in retained["function_grants"] if row[0] != "assert_case_terminal_census"
        ]
        for name in ("task_graph_contexts", "task_graph_revisions"):
            retained["tables"]["aep." + name]["policies"] = [
                row
                for row in retained["tables"]["aep." + name]["policies"]
                if row[0] != census.POLICY
            ]
        assert retained == before
        evidence(
            "census-successor.json",
            dict(
                fingerprint=schema.fingerprint(after),
                catalog=after,
                exact_delta=dict(functions=1, policies=2),
                migration_under_test_called=False,
            ),
        )
        connection.rollback()
    with predecessor.connect() as observer:
        assert (
            schema.observe_catalog(
                observer,
                predecessor.bindings,
                predecessor.service,
                **arguments(predecessor),
                successor=False,
            )
            == before
        )


@pytest.fixture(scope="module")
def database(predecessor):
    with predecessor.connect() as connection:
        migrate_case_terminal_census(
            connection, predecessor.bindings, predecessor.service, **arguments(predecessor)
        )
    # This fixture-only wrapper has no product route or credential. Keep it out
    # of the product namespace and remove it before returning the database owner.
    with predecessor.connect() as connection:
        connection.execute("CREATE SCHEMA aep_census_fixture")
        connection.execute(
            sql.SQL(
                "CREATE FUNCTION aep_census_fixture.invoke({}) RETURNS void LANGUAGE plpgsql "
                "SECURITY DEFINER VOLATILE SET search_path=pg_catalog,pg_temp AS "
                "'BEGIN PERFORM aep.assert_case_terminal_census($1,$2,$3,$4,$5); END'"
            ).format(sql.SQL(census.ARGUMENTS))
        )
        connection.execute(
            "REVOKE ALL ON FUNCTION aep_census_fixture.invoke(text,text,text,timestamptz,timestamptz) FROM PUBLIC"
        )
        connection.execute(
            sql.SQL("GRANT USAGE ON SCHEMA aep_census_fixture TO {}").format(
                sql.Identifier(predecessor.service["case_command_control_role"])
            )
        )
        connection.execute(
            sql.SQL(
                "GRANT EXECUTE ON FUNCTION aep_census_fixture.invoke(text,text,text,timestamptz,timestamptz) TO {}"
            ).format(sql.Identifier(predecessor.service["case_command_control_role"]))
        )
    try:
        yield predecessor
    finally:
        with predecessor.connect() as connection:
            connection.execute(
                "DROP FUNCTION aep_census_fixture.invoke(text,text,text,timestamptz,timestamptz)"
            )
            connection.execute("DROP SCHEMA aep_census_fixture")
        assert predecessor.observe("SELECT to_regnamespace('aep_census_fixture')") == [(None,)]


@contextmanager
def original(database, operation="seal_case_generation"):
    fixture = message.seed(database)
    with loader.enrolled(database, fixture, operation) as protocol:
        yield fixture, protocol


def call(connection, fixture, protocol, *, case_id=None, binding=None, direct=False):
    initial.prologue(connection)
    name = "aep.assert_case_terminal_census" if direct else "aep_census_fixture.invoke"
    cursor = connection.execute(
        sql.SQL("SELECT {}(%s,%s,%s,%s,%s)").format(sql.SQL(name)),
        (
            case_id or fixture["identity"]["case_id"],
            binding or fixture["identity"]["workflow_binding_id"],
            protocol.peer.fingerprint,
            protocol.peer.not_before,
            protocol.peer.not_after,
        ),
    )
    assert cursor.description[0].type_code == 2278  # PostgreSQL void, not a permit/receipt.
    cursor.fetchone()


@contextmanager
def scoped(database, fixture, *, runtime=False, principal="census-other-principal"):
    with database.connect(runtime=runtime) as connection:
        connection.execute(
            "SELECT set_config('aep.tenant_id',%s,true),set_config('aep.project_id',%s,true),set_config('aep.principal_id',%s,true)",
            (*fixture["scope"].values(), principal),
        )
        yield connection


def graph_context(connection, fixture):
    raw = canonical_json(graph.policy())
    connection.execute(
        "INSERT INTO aep.task_graph_contexts(tenant_id,application_project_id,run_id,principal_id,original_policy_bytes,current_policy_bytes) "
        "VALUES(%s,%s,'census-run','census-other-principal',%s,%s)",
        (*fixture["scope"].values(), raw, raw),
    )


def writer_prerequisites(database, fixture, table):
    with scoped(database, fixture) as connection:
        if table == "task_permission_authorities":
            connection.execute(
                "INSERT INTO aep.task_permission_heads VALUES(%s,%s,'census-task','{}')",
                tuple(fixture["scope"].values()),
            )
        elif table == "task_graph_revisions":
            graph_context(connection, fixture)


def write_row(connection, fixture, table):
    scope = tuple(fixture["scope"].values())
    if table == "task_permission_heads":
        connection.execute(
            "INSERT INTO aep.task_permission_heads VALUES(%s,%s,'census-task','{}')", scope
        )
    elif table in ("task_permission_records", "approvals"):
        key = "review_id" if table == "task_permission_records" else "approval_id"
        connection.execute(
            sql.SQL(
                "INSERT INTO aep.{}(tenant_id,application_project_id,{},task_id,record) VALUES(%s,%s,'census-item','census-task','{}')"
            ).format(sql.Identifier(table), sql.Identifier(key), sql.SQL("{}")),
            scope,
        )
    elif table == "task_permission_authorities":
        principal = fixture["rows"][2]["record"]["principal_id"]
        connection.execute(
            "INSERT INTO aep.task_permission_authorities VALUES(%s,%s,'census-task',%s,'{}')",
            (*scope, principal),
        )
    elif table == "task_graph_contexts":
        graph_context(connection, fixture)
    else:
        assert table == "task_graph_revisions"
        policy = hashlib.sha256(canonical_json(graph.policy())).hexdigest()
        request = dict(
            operation_id="census-append",
            run_id="census-run",
            expected_revision=0,
            original_policy_digest=policy,
            current_policy_digest=policy,
            tasks=[graph.task("census-task")],
        )
        connection.execute(
            "INSERT INTO aep.task_graph_revisions(tenant_id,application_project_id,run_id,operation_id,request_bytes) VALUES(%s,%s,'census-run','census-append',%s)",
            (*scope, canonical_json(request)),
        )


def wait_blocked(database, pid, table):
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        if database.observe(
            "SELECT 1 FROM pg_locks WHERE pid=%s AND relation=to_regclass(%s) AND NOT granted",
            (pid, "aep." + table),
        ):
            return
        time.sleep(0.01)
    raise AssertionError("Declared writer did not reach the expected relation lock")


def test_void_census_derives_scope_retains_locks_and_changes_no_original(database):
    with original(database) as (fixture, protocol):
        before = loader.snapshot(database, fixture)
        with psycopg.connect(database.service_urls["case_command_control"]) as connection:
            connection.execute(
                "SELECT set_config('aep.tenant_id','forged',true),set_config('aep.project_id','forged',true),set_config('aep.principal_id','forged',true)"
            )
            call(connection, fixture, protocol)
            assert connection.execute(
                "SELECT current_setting('aep.tenant_id'),current_setting('aep.project_id'),current_setting('aep.principal_id')"
            ).fetchone() == (*fixture["scope"].values(), "")
            assert connection.execute(
                "SELECT count(DISTINCT relation) FROM pg_locks WHERE pid=pg_backend_pid() AND granted AND mode='ShareLock' AND relation=ANY(%s::regclass[])",
                (["aep." + n for n in census.TABLES],),
            ).fetchone() == (6,)
        assert loader.snapshot(database, fixture) == before


@pytest.mark.parametrize("table", census.TABLES)
def test_committed_before_census_is_observed_including_other_principal_graph_rows(database, table):
    with original(database) as (fixture, protocol):
        writer_prerequisites(database, fixture, table)
        with scoped(database, fixture) as connection:
            write_row(connection, fixture, table)
        if table in census.GRAPH_TABLES:
            with scoped(
                database, fixture, runtime=True, principal="different-principal"
            ) as connection:
                assert connection.execute(
                    sql.SQL("SELECT count(*) FROM aep.{}").format(sql.Identifier(table))
                ).fetchone() == (0,)
        with (
            psycopg.connect(database.service_urls["case_command_control"]) as connection,
            pytest.raises(psycopg.Error) as caught,
        ):
            call(connection, fixture, protocol)
        assert caught.value.sqlstate == "P0409"


@pytest.mark.parametrize("table", census.TABLES)
def test_census_first_blocks_each_actual_writer_until_same_transaction_ends(database, table):
    # Prepare the competing project before the active C10 original: seed owns
    # one shared configuration-publication head in this disposable fixture.
    competing = message.seed(database)
    writer_prerequisites(database, competing, table)
    with original(database) as (fixture, protocol):
        # Other-project prerequisites isolate each FK-dependent writer. The
        # selected conservative locks are table-wide, including other projects.
        entered, pid = Event(), []

        def write():
            with scoped(database, competing) as connection:
                pid.append(connection.info.backend_pid)
                entered.set()
                write_row(connection, competing, table)

        with ThreadPoolExecutor(max_workers=1) as executor:
            with psycopg.connect(database.service_urls["case_command_control"]) as connection:
                call(connection, fixture, protocol)
                future = executor.submit(write)
                assert entered.wait(1)
                wait_blocked(database, pid[0], table)
                assert not future.done()
            future.result(timeout=3)


@pytest.mark.parametrize(
    "operation", ("commit_initial_create", "commit_case_message", "load_case_commands")
)
def test_actual_other_purpose_cannot_invoke_census(database, operation):
    with original(database, operation) as (fixture, protocol):
        before = loader.snapshot(database, fixture)
        with psycopg.connect(database.service_urls["case_command_control"]) as connection:
            with pytest.raises(psycopg.Error) as caught:
                call(connection, fixture, protocol)
            assert caught.value.sqlstate == "P0403"
        assert loader.snapshot(database, fixture) == before


@pytest.mark.parametrize(
    "change", ("case", "binding", "revoked", "build", "recovery", "peer_expired")
)
def test_current_original_and_exact_association_refusals(database, change):
    other = message.seed(database) if change in {"case", "binding"} else None
    with original(database) as (fixture, protocol):
        options = {}
        if change in {"case", "binding"}:
            assert other is not None
            options["case_id" if change == "case" else "binding"] = other["identity"][
                "case_id" if change == "case" else "workflow_binding_id"
            ]
        elif change == "revoked":
            assert revoke(protocol)["revision"] == 2
        elif change == "build":
            initial.fixture_mutation(
                database,
                fixture,
                "UPDATE aep.workflow_bindings SET record=jsonb_set(record,'{worker_build_id}','\"other\"') WHERE tenant_id=%s",
                (fixture["scope"]["tenant_id"],),
            )
        elif change == "recovery":
            initial.fixture_mutation(
                database,
                fixture,
                "UPDATE aep.local_platforms SET recovery_generation='other' WHERE deployment_id=%s AND environment_id=%s",
                (database.service["deployment_id"], database.service["environment_id"]),
            )
        else:
            # Deliberate unauthenticated peer scalar is a negative only.
            protocol.peer = SimpleNamespace(
                fingerprint=protocol.peer.fingerprint,
                not_before=protocol.peer.not_before,
                not_after=datetime.now(UTC) - timedelta(seconds=1),
            )
        before = loader.snapshot(database, fixture)
        with psycopg.connect(database.service_urls["case_command_control"]) as connection:
            with pytest.raises(psycopg.Error) as caught:
                call(connection, fixture, protocol, **options)
            assert (
                caught.value.sqlstate
                == {
                    "case": "P0404",
                    "binding": "P0404",
                    "revoked": "P0403",
                    "build": "P0409",
                    "recovery": "P0503",
                    "peer_expired": "P0401",
                }[change]
            )
        assert loader.snapshot(database, fixture) == before


@pytest.mark.parametrize(
    "login",
    (
        "runtime",
        "case_command_control",
        "case_initial_writer",
        "case_jira_producer",
        "effect_control",
    ),
)
def test_no_direct_census_execution_or_owner_role_assumption(database, login):
    url = (
        database.runtime_urls["application_db"]
        if login == "runtime"
        else database.service_urls[login]
    )
    with psycopg.connect(url) as connection:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute(
                "SELECT aep.assert_case_terminal_census('x','y',repeat('a',64),now(),now())"
            )
        connection.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute(
                sql.SQL("SET ROLE {}").format(
                    sql.Identifier(database.bindings["application"]["owner_role"])
                )
            )


def test_owner_effective_role_without_command_session_is_not_authority(database):
    with original(database) as (fixture, protocol):
        with database.connect() as connection, pytest.raises(psycopg.Error) as caught:
            call(connection, fixture, protocol, direct=True)
        assert caught.value.sqlstate == "P0403"


def test_older_repeatable_read_snapshot_refuses_after_other_principal_commit(database):
    with (
        original(database) as (fixture, protocol),
        psycopg.connect(database.service_urls["case_command_control"]) as connection,
    ):
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        connection.execute("SELECT txid_current_snapshot()")
        with scoped(database, fixture) as writer:
            graph_context(writer, fixture)
        with pytest.raises(psycopg.Error) as caught:
            call(connection, fixture, protocol)
        assert caught.value.sqlstate == "P0403"


@contextmanager
def waiting_census(database, fixture, protocol):
    ready, connections = Event(), []

    def invoke():
        with psycopg.connect(database.service_urls["case_command_control"]) as connection:
            connections.append(connection)
            connection.execute("SELECT txid_current_snapshot()")
            ready.set()
            try:
                call(connection, fixture, protocol)
                return "returned"
            except psycopg.Error as error:
                connection.rollback()
                return error.sqlstate

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(invoke)
        try:
            assert ready.wait(1)
            wait_blocked(database, connections[0].info.backend_pid, census.TABLES[0])
            yield future, connections[0]
        finally:
            future.result(timeout=6)


def test_read_committed_postwait_query_observes_other_principal_commit(database):
    with original(database) as (fixture, protocol), scoped(database, fixture) as writer:
        # Hold the first selected lock while a later relation's new row is
        # invisible to the waiting transaction's earlier snapshot.
        writer.execute("LOCK TABLE aep.task_permission_heads IN ROW EXCLUSIVE MODE")
        graph_context(writer, fixture)
        with waiting_census(database, fixture, protocol) as (future, _):
            writer.commit()
            assert future.result(timeout=3) == "P0409"


@pytest.mark.parametrize("exit_kind", ("timeout", "cancel"))
def test_wait_failure_rolls_back_without_business_effect(database, exit_kind):
    with original(database) as (fixture, protocol):
        before = loader.snapshot(database, fixture)
        with scoped(database, fixture) as writer:
            writer.execute("LOCK TABLE aep.task_permission_heads IN ROW EXCLUSIVE MODE")
            with waiting_census(database, fixture, protocol) as (future, connection):
                if exit_kind == "cancel":
                    connection.cancel()
                assert future.result(timeout=3) == ("57014" if exit_kind == "cancel" else "55P03")
        assert loader.snapshot(database, fixture) == before


def test_savepoint_rollback_removes_locks_and_next_call_rechecks_rows(database):
    with original(database) as (fixture, protocol):
        before = loader.snapshot(database, fixture)
        with psycopg.connect(database.service_urls["case_command_control"]) as connection:
            connection.execute("SAVEPOINT before_census")
            call(connection, fixture, protocol)
            connection.execute("ROLLBACK TO SAVEPOINT before_census")
            assert connection.execute(
                "SELECT count(*) FROM pg_locks WHERE pid=pg_backend_pid() AND mode='ShareLock' AND relation=ANY(%s::regclass[])",
                (["aep." + name for name in census.TABLES],),
            ).fetchone() == (0,)
            with scoped(database, fixture) as writer:
                graph_context(writer, fixture)
            with pytest.raises(psycopg.Error) as caught:
                call(connection, fixture, protocol)
            assert caught.value.sqlstate == "P0409"
        assert loader.snapshot(database, fixture) == before


def test_expiry_is_rechecked_after_source_lock_wait(database):
    class ShortWorker(loader.ObservedWorker):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.expected["expires_at"] = (datetime.now(UTC) + timedelta(seconds=4)).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
            self.worker_file.write_bytes(canonical_json(self.expected))

    # Declared fixture issuer observation lifetime; production registration and
    # helper are unchanged, and no registration row is updated after issuance.
    with (
        patch.object(loader, "ObservedWorker", ShortWorker),
        original(database) as (fixture, protocol),
    ):
        expires = datetime.fromisoformat(protocol.expected["expires_at"].replace("Z", "+00:00"))
        time.sleep(max(0, (expires - datetime.now(UTC)).total_seconds() - 1))
        with scoped(database, fixture) as writer:
            writer.execute("LOCK TABLE aep.task_permission_heads IN ROW EXCLUSIVE MODE")
            with waiting_census(database, fixture, protocol) as (future, _):
                time.sleep(max(0, (expires - datetime.now(UTC)).total_seconds()) + 0.05)
                writer.rollback()
                assert future.result(timeout=3) == "P0403"


DRIFT = (
    "ALTER FUNCTION aep.assert_case_terminal_census(text,text,text,timestamptz,timestamptz) STABLE",
    "ALTER FUNCTION aep.assert_case_terminal_census(text,text,text,timestamptz,timestamptz) SECURITY DEFINER",
    "GRANT EXECUTE ON FUNCTION aep.assert_case_terminal_census(text,text,text,timestamptz,timestamptz) TO PUBLIC",
    "DROP POLICY case_terminal_census_scope ON aep.task_graph_contexts",
    "ALTER POLICY case_terminal_census_scope ON aep.task_graph_revisions USING (true)",
    "ALTER POLICY case_terminal_census_scope ON aep.task_graph_contexts TO PUBLIC",
    "CREATE POLICY census_hiding ON aep.task_graph_contexts AS RESTRICTIVE FOR SELECT USING (false)",
    "ALTER TABLE aep.task_graph_contexts NO FORCE ROW LEVEL SECURITY",
    "ALTER TABLE aep.task_graph_revisions DISABLE ROW LEVEL SECURITY",
    "CREATE TABLE aep.unaccounted_producer (id text)",
    "CREATE FUNCTION aep.unaccounted_definer() RETURNS void LANGUAGE plpgsql SECURITY DEFINER AS 'BEGIN RETURN; END'",
    "ALTER TABLE aep.task_graph_contexts ADD COLUMN unaccounted text",
)


@pytest.mark.parametrize(
    "mutation",
    DRIFT,
    ids=[
        "volatility",
        "definer",
        "public",
        "missing-policy",
        "broad-policy",
        "wrong-role",
        "restrictive",
        "force-rls",
        "rls",
        "relation",
        "callable",
        "column",
    ],
)
def test_complete_catalog_refuses_drift_without_repair_and_rollback_restores(database, mutation):
    with database.connect() as connection:
        schema.verify_case_terminal_census(
            connection, database.bindings, database.service, **arguments(database)
        )
        connection.execute(mutation)
        with pytest.raises(ValueError):
            migrate_case_terminal_census(
                connection, database.bindings, database.service, **arguments(database)
            )
        connection.rollback()
    with database.connect() as observer:
        schema.verify_case_terminal_census(
            observer, database.bindings, database.service, **arguments(database)
        )


def test_exact_migration_replay_preserves_complete_catalog_and_original_grants(database):
    with database.connect() as connection:
        before = schema.observe_catalog(
            connection, database.bindings, database.service, **arguments(database), successor=True
        )
        migrate_case_terminal_census(
            connection, database.bindings, database.service, **arguments(database)
        )
        assert (
            schema.observe_catalog(
                connection,
                database.bindings,
                database.service,
                **arguments(database),
                successor=True,
            )
            == before
        )


def test_ordinary_graph_append_and_principal_visibility_are_unchanged(database):
    fixture = message.seed(database)
    with scoped(database, fixture) as owner:
        graph_context(owner, fixture)
    with scoped(database, fixture, runtime=True, principal="different-principal") as runtime:
        assert runtime.execute("SELECT count(*) FROM aep.task_graph_contexts").fetchone() == (0,)
        with pytest.raises(psycopg.errors.CheckViolation):
            write_row(runtime, fixture, "task_graph_revisions")
    with scoped(database, fixture, runtime=True) as runtime:
        write_row(runtime, fixture, "task_graph_revisions")
        assert runtime.execute("SELECT revision FROM aep.task_graph_revisions").fetchone() == (1,)
    with scoped(database, fixture, runtime=True, principal="different-principal") as runtime:
        assert runtime.execute("SELECT count(*) FROM aep.task_graph_revisions").fetchone() == (0,)


@pytest.mark.parametrize("drift", ("function_owner", "runtime_bypass"))
def test_privileged_catalog_fault_is_refused_in_original_migration_context(database, drift):
    # Privileged negative-only fault injection in this disposable database.
    # The verifier runs after restoring the actual migration session/owner pair;
    # no positive helper authority is supplied by this seam.
    domain = database.bindings["application"]
    with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as fault:
        if drift == "function_owner":
            fault.execute(
                sql.SQL(
                    "ALTER FUNCTION aep.assert_case_terminal_census(text,text,text,timestamptz,timestamptz) OWNER TO {}"
                ).format(sql.Identifier(domain["runtime_role"]))
            )
        else:
            fault.execute(
                sql.SQL("ALTER ROLE {} BYPASSRLS").format(sql.Identifier(domain["runtime_role"]))
            )
        fault.execute(
            sql.SQL("SET SESSION AUTHORIZATION {}").format(sql.Identifier(domain["migration_role"]))
        )
        fault.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(domain["owner_role"])))
        with pytest.raises(ValueError):
            schema.verify_case_terminal_census(
                fault, database.bindings, database.service, **arguments(database)
            )
        fault.rollback()
    with database.connect() as observer:
        schema.verify_case_terminal_census(
            observer, database.bindings, database.service, **arguments(database)
        )
