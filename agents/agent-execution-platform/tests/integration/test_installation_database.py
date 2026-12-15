"""Full original DB producer: actual signed inputs, review, TLS API/Git and MinIO.

Custodian setup contains no platform anchor or journal attachment. Declared
wire/restore faults are separate from ordinary creation proof. Run --assert=plain.
"""

from __future__ import annotations

import asyncio
import copy
import json
import os
import threading
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from tests.fixtures.foundation import protected_file
from tests.fixtures.installation_database import (
    CommitReplyProxy,
    observed_database_children,
    original_database_fixture,
)
from tests.fixtures.installation_witness import Reply
from tests.integration.test_installation_originals import package_resources as package_resources
from tests.integration.test_installation_originals import verifier as verifier
from tests.integration.test_workspace_custody_s3 import objects as objects
from tests.unit.test_installation_preview import (
    current_package_resources as current_package_resources,
)

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import installation_database
from ai_support.deployment_control.installation_database import (
    InstallationDatabaseError,
    initialize_original_database,
)
from ai_support.local_operators.journal import InstallationLocator, digest

pytestmark = pytest.mark.local_network


@pytest.fixture
def trial(tmp_path, monkeypatch, record_property, request):
    wheel_path = os.environ.get("AEP_TEST_MIGRATION_WHEEL")
    if not wheel_path:
        pytest.skip("Explicit ordinary application wheel required")
    wheel = Path(wheel_path).resolve(strict=True).read_bytes()
    tools = request.getfixturevalue("verifier")
    request.getfixturevalue("package_resources")
    storage = request.getfixturevalue("objects")
    record_property(
        "installation_database_product_origin", str(Path(installation_database.__file__).resolve())
    )
    with (
        observed_database_children(monkeypatch),
        original_database_fixture(
            tmp_path, storage, monkeypatch, record_property, tools, application_wheel=wheel
        ) as value,
    ):
        yield value


async def execute(arguments):
    try:
        async with asyncio.timeout(450):
            return await initialize_original_database(**arguments)
    finally:
        # Explicit fixture cleanup never substitutes for a product return fence.
        assert arguments["witness"].close(), "Supplied witness cleanup remains"


def run(trial, root, **changes):
    return asyncio.run(execute(trial.arguments(root, **changes)))


def refused(trial, root, **changes):
    with pytest.raises(InstallationDatabaseError, match="^installation_database_unresolved$"):
        run(trial, root, **changes)


def db_puts(trial):
    return [
        row
        for row, _ in trial.journal.witness_peer.events
        if row.method == "PUT" and row.key == trial.witness_key
    ]


def verify_complete(trial, root, result):
    assert result.state == "present" and result.operation_id == trial.authority["operation_id"]
    assert result.implementation == "binary" and 180000 <= result.libpq_version < 190000
    locator = InstallationLocator((root / "journal-installation.json").read_bytes())
    trial.journal.observed_journal(root, locator)
    origin = trial.expected_origin(locator.values())
    manifest = strict_json(trial.migration_manifest)
    expected_schema_origin = {
        "format": "aep.installation-schema-origin.v1",
        "authority_sha256": digest(canonical_json(trial.schema_authority)),
        "database_origin_sha256": digest(canonical_json(origin)),
        **{
            key: trial.schema_authority[key]
            for key in (
                "operation_id",
                "release_manifest_sha256",
                "migration_artifact_id",
                "migration_manifest_sha256",
                "wheel_artifact_id",
                "wheel_sha256",
            )
        },
        "package_files_sha256": digest(canonical_json(manifest["files"])),
        "runtime_lock_sha256": manifest["runtime_lock_sha256"],
        "target_version": 62,
        "postconditions_version": 12,
    }
    assert trial.database.observe("SELECT singleton,origin FROM aep.application_schema_origin") == [
        (True, expected_schema_origin)
    ]
    assert trial.database.observe(
        "SELECT version,checksum FROM aep.application_migration_checksums ORDER BY version"
    ) == [(unit["version"], unit["checksum"]) for unit in manifest["units"]]
    ledger = sql.Identifier("aep", trial.binding["migration_ledger"].split(".")[-1])
    assert trial.database.observe(
        sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger).as_string()
    ) == [(i,) for i in range(1, 63)]
    schema_versions = trial.schema_versions()
    assert len(schema_versions) == 3 and {v[1]["phase"] for v in schema_versions} == {
        "prepared",
        "sql_dispatched",
        "complete",
    }
    assert all(v[1]["schema"]["origin"] == expected_schema_origin for v in schema_versions)
    pin = {"pin": trial.journal.planned_pin, "installation": locator.values()}
    rows = trial.rows()
    anchor = json.loads(rows["local_platforms"][0][0])
    attachment = json.loads(rows["local_journal_pins"][0][0])
    assert len(rows["local_platforms"]) == len(rows["local_journal_pins"]) == 1
    assert anchor["original_installation"] == origin
    assert (
        anchor["completed_enrollment"],
        anchor["epoch"],
        anchor["sequence"],
        anchor["head_sha256"],
    ) == (False, 0, 0, "0" * 64)
    assert attachment["record"] == pin
    assert all(
        not values
        for table, values in rows.items()
        if table not in {"local_platforms", "local_journal_pins"}
    )
    versions = trial.versions()
    assert len(versions) == 3 and {row[1]["phase"] for row in versions} == {
        "prepared",
        "sql_dispatched",
        "complete",
    }
    for _version, record, _etag, raw in versions:
        assert record == {
            "format": "aep.installation-database-witness.v1",
            "origin": origin,
            "pin_record": pin,
            "witness": trial.journal.authority["witness"],
            "phase": record["phase"],
        }
        assert raw == canonical_json(record)
    return rows, versions


def test_real_chain_creates_only_original_pair_and_exact_replay(trial):
    root = trial.provision()
    assert trial.schema_absent()
    first = run(trial, root)
    before = verify_complete(trial, root, first)
    assert run(trial, root) == first
    assert verify_complete(trial, root, first) == before
    assert len(db_puts(trial)) == 3
    for domain in ("knowledge_db", "memory_db"):
        assert (
            trial.database.observe("SELECT 1 FROM pg_namespace WHERE nspname='aep'", domain=domain)
            == []
        )


def test_two_independent_roots_share_one_actual_original_pair(trial):
    roots = [trial.provision("one"), trial.provision("two")]
    arguments = [trial.arguments(root) for root in roots]

    async def compete():
        return await asyncio.gather(
            *(execute(value) for value in arguments), return_exceptions=True
        )

    results = asyncio.run(compete())
    assert any(
        type(result) is installation_database.OriginalDatabaseObservation for result in results
    )
    assert all(
        type(result)
        in {installation_database.OriginalDatabaseObservation, InstallationDatabaseError}
        for result in results
    )
    for root in roots:
        verify_complete(trial, root, run(trial, root))
    assert len(trial.versions()) == 3
    assert (
        sum(
            1
            for request, status in trial.journal.witness_peer.events
            if request.key == trial.witness_key
            and request.phase == "sql_dispatched"
            and status == 200
        )
        == 1
    )


@pytest.mark.parametrize(
    "fault",
    ["original", "journal", "profile", "binding", "generation", "operation", "ca", "unknown_field"],
)
def test_contradictory_custodian_input_refuses_before_any_effect(trial, fault):
    authority = copy.deepcopy(trial.authority)
    if fault in {"original", "journal", "profile", "binding"}:
        authority[
            {
                "original": "original_authority_sha256",
                "journal": "journal_authority_sha256",
                "profile": "profile_sha256",
                "binding": "binding_sha256",
            }[fault]
        ] = "f" * 64
    elif fault == "generation":
        authority["identity"]["recovery_generation"] = "different-generation"
    elif fault == "operation":
        authority["operation_id"] = trial.journal.journal_authority["operation_id"]
    elif fault == "ca":
        authority["target"]["ca_sha256"] = "f" * 64
    else:
        authority["extra"] = True
    root = trial.provision(authority=authority)
    refused(trial, root)
    assert trial.schema_absent()
    assert not trial.versions() and not trial.journal.pin_posts() and trial.journal.git.pushes == 0


def test_wrong_database_password_never_consumes_sql_dispatch(trial):
    root = trial.provision(password=b"synthetic-wrong-password")
    refused(trial, root)
    assert trial.schema_absent()
    assert {row[1]["phase"] for row in trial.versions()} <= {"prepared"}
    assert not any(row.phase == "sql_dispatched" for row in db_puts(trial))


def test_actual_sql_rollback_consumes_dispatch_and_is_never_resent(trial):
    root = trial.provision()
    injected = False

    def inject_after_schema(request, response):
        nonlocal injected
        if (
            request.key == trial.schema_witness_key
            and request.method == "PUT"
            and request.phase == "complete"
        ):
            assert response.status == 200 and not injected
            # Declared negative anchor trial: product creates the schema first,
            # then the fixture injects a rejecting trigger before anchor dispatch.
            with trial.database.connect() as connection:
                connection.execute(
                    "CREATE FUNCTION aep.fixture_reject_pin() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'declared rollback'; END $$"
                )
                connection.execute(
                    "CREATE TRIGGER fixture_reject_pin BEFORE INSERT ON aep.local_journal_pins FOR EACH ROW EXECUTE FUNCTION aep.fixture_reject_pin()"
                )
            injected = True
        return response

    trial.journal.witness_peer.after_response = inject_after_schema
    refused(trial, root)
    assert injected
    trial.journal.witness_peer.after_response = None
    assert all(not rows for rows in trial.rows().values())
    assert {row[1]["phase"] for row in trial.versions()} == {"prepared", "sql_dispatched"}
    with trial.database.connect() as connection:
        connection.execute("DROP TRIGGER fixture_reject_pin ON aep.local_journal_pins")
    before = trial.versions()
    refused(trial, root)
    assert trial.versions() == before and all(not rows for rows in trial.rows().values())


@pytest.mark.parametrize("phase", ["sql_dispatched", "complete"])
def test_lost_actual_witness_write_reply_reconciles_without_resend(trial, phase):
    root = trial.provision()
    dropped = False

    def lose(request, response):
        nonlocal dropped
        if (
            request.key == trial.witness_key
            and request.method == "PUT"
            and request.phase == phase
            and not dropped
        ):
            assert response.status == 200
            dropped = True
            return False
        return response

    trial.journal.witness_peer.after_response = lose
    refused(trial, root)
    assert dropped
    trial.journal.witness_peer.after_response = None
    before = trial.versions()
    if phase == "sql_dispatched":
        assert all(not rows for rows in trial.rows().values())
        refused(trial, root)
        assert all(not rows for rows in trial.rows().values())
    else:
        verify_complete(trial, root, run(trial, root))
    assert trial.versions() == before


@pytest.mark.parametrize("operation", ["schema", "anchor"])
def test_lost_actual_commit_reply_uses_fresh_readback_and_never_resends(trial, operation):
    with CommitReplyProxy(trial.database, operation=operation) as proxy:
        # Explicit endpoint selection precedes writing the custodian original.
        trial.authority["target"]["port"] = proxy.port
        root = trial.provision()
        first = run(trial, root)
        verify_complete(trial, root, first)
        assert proxy.committed.is_set() and proxy.matched_commits == proxy.dropped == 1
        assert run(trial, root) == first
        assert proxy.matched_commits == 1


def test_cancel_after_real_dispatch_cas_cannot_resend(trial):
    root, entered = trial.provision(), threading.Event()
    peer = trial.journal.witness_peer

    def hold(request, reply):
        if (
            request.key == trial.witness_key
            and request.method == "PUT"
            and request.phase == "sql_dispatched"
        ):
            assert reply.status == 200
            entered.set()
            assert peer.release.wait(10)
        return reply

    peer.after_response = hold

    async def cancel():
        arguments = trial.arguments(root)
        task = asyncio.create_task(execute(arguments))
        try:
            assert await asyncio.to_thread(entered.wait, 120)
            task.cancel()
            peer.release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            peer.release.set()
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    asyncio.run(cancel())
    peer.after_response = None
    assert all(not rows for rows in trial.rows().values())
    before = trial.versions()
    refused(trial, root)
    assert trial.versions() == before and all(not rows for rows in trial.rows().values())


@pytest.mark.parametrize("fault", ["missing", "partial", "legacy"])
def test_restored_missing_or_partial_rows_stay_unresolved(trial, fault):
    root = trial.provision()
    verify_complete(trial, root, run(trial, root))
    options = conninfo_to_dict(trial.database.admin_url)
    options["dbname"] = "application_db"
    # Declared database restore corruption after a completed original trial.
    with psycopg.connect(**options) as connection:
        connection.execute("SET session_replication_role=replica")
        if fault in {"missing", "partial"}:
            connection.execute(
                "DELETE FROM aep.local_journal_pins WHERE deployment_id=%s AND environment_id=%s",
                trial.journal.scope.key(),
            )
        if fault == "missing":
            connection.execute(
                "DELETE FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s",
                trial.journal.scope.key(),
            )
        elif fault == "legacy":
            connection.execute(
                "UPDATE aep.local_platforms SET original_installation=NULL WHERE deployment_id=%s AND environment_id=%s",
                trial.journal.scope.key(),
            )
    before, versions = trial.rows(), trial.versions()
    refused(trial, root)
    assert trial.rows() == before and trial.versions() == versions


def test_replaced_namespace_after_journal_creation_prevents_database_dispatch(trial):
    root = trial.provision()
    target = trial.journal.target
    namespace_path = "/api/v1/namespaces/" + target.runtime.namespace
    replacement_uid = "00000000-0000-4000-8000-000000000001"
    assert target.objects[namespace_path]["metadata"]["uid"] != replacement_uid
    replacement_applied = False

    def replaced(request, response):
        nonlocal replacement_applied
        if (
            request.key == trial.journal.journal_key
            and request.phase == "complete"
            and request.method == "PUT"
        ):
            assert response.status == 200
            target.objects[namespace_path]["metadata"]["uid"] = replacement_uid
            replacement_applied = True
        return response

    trial.journal.witness_peer.after_response = replaced
    refused(trial, root)
    assert replacement_applied
    assert target.objects[namespace_path]["metadata"]["uid"] == replacement_uid
    assert not trial.versions() and trial.schema_absent()


def test_exact_database_witness_version_unavailable_refuses_readback(trial):
    root = trial.provision()
    verify_complete(trial, root, run(trial, root))
    before = trial.rows(), trial.versions()

    def unavailable(request):
        if request.key == trial.witness_key and request.method == "GET" and request.version_id:
            return Reply(404, (("Content-Length", "0"),), b"")
        return None

    trial.journal.witness_peer.before_request = unavailable
    refused(trial, root)
    assert (trial.rows(), trial.versions()) == before


def test_stale_prepared_read_cannot_win_a_second_dispatch_cas(trial, monkeypatch):
    from ai_support.deployment_control.installation_database_io import DatabaseChildOwner

    # Forward the real SQL owner unchanged; record only its nonsecret mode.
    # This observer neither supplies a result nor changes a dispatch decision.
    sql_modes = []
    original_run = DatabaseChildOwner.run

    def observe_mode(owner, mode, *args, **kwargs):
        sql_modes.append(mode)
        return original_run(owner, mode, *args, **kwargs)

    monkeypatch.setattr(DatabaseChildOwner, "run", observe_mode)
    root = trial.provision()
    peer = trial.journal.witness_peer
    dropped = False

    def lose_dispatch(request, response):
        nonlocal dropped
        if (
            request.key == trial.witness_key
            and request.method == "PUT"
            and request.phase == "sql_dispatched"
            and not dropped
        ):
            assert response.status == 200
            dropped = True
            return False
        return response

    peer.after_response = lose_dispatch
    refused(trial, root)
    assert dropped and sql_modes == ["preflight"]
    assert all(not rows for rows in trial.rows().values())
    versions = trial.versions()
    assert len(versions) == 2
    assert {row[1]["phase"] for row in versions} == {"prepared", "sql_dispatched"}
    prepared = next(row for row in versions if row[1]["phase"] == "prepared")

    def stale(request, response):
        if (
            request.key == trial.witness_key
            and request.method == "GET"
            and request.version_id is None
        ):
            return Reply(
                200,
                (
                    ("ETag", prepared[2]),
                    ("x-amz-version-id", prepared[0]),
                    ("Content-Length", str(len(prepared[3]))),
                ),
                prepared[3],
            )
        return response

    peer.after_response = stale
    before = trial.rows()
    boundary = len(peer.events)
    refused(trial, root)
    assert trial.rows() == before and trial.versions() == versions
    rejected = [
        (request, status)
        for request, status in peer.events[boundary:]
        if request.key == trial.witness_key
        and request.method == "PUT"
        and request.phase == "sql_dispatched"
    ]
    assert len(rejected) == 1 and rejected[0][1] == 412
    assert rejected[0][0].if_match == prepared[2]
    assert sql_modes == ["preflight", "preflight"]


def test_changed_authority_during_actual_verification_never_reaches_sql(trial):
    root = trial.provision()
    peer = trial.journal.witness_peer
    changed = False

    def mutate(request, response):
        nonlocal changed
        if (
            request.method == "PUT"
            and request.key == trial.journal.journal_key
            and request.phase == "complete"
            and not changed
        ):
            changed = True
            value = copy.deepcopy(trial.authority)
            value["operation_id"] = "changed-during-trial"
            (root / "database-authority.json").write_bytes(canonical_json(value))
        return response

    peer.after_response = mutate
    refused(trial, root)
    assert changed and not trial.versions() and trial.schema_absent()


def test_partial_local_journal_locator_is_not_overwritten_or_adopted(trial):
    root = trial.provision()
    protected_file(root / "journal-installation.json", b"{partial")
    refused(trial, root)
    assert (root / "journal-installation.json").read_bytes() == b"{partial"
    assert not trial.versions() and trial.schema_absent()


def test_lost_schema_dispatch_ack_never_sends_creation(trial):
    root = trial.provision()
    dropped = False

    def lose(request, response):
        nonlocal dropped
        if (
            request.key == trial.schema_witness_key
            and request.method == "PUT"
            and request.phase == "sql_dispatched"
            and not dropped
        ):
            assert response.status == 200
            dropped = True
            return False
        return response

    trial.journal.witness_peer.after_response = lose
    refused(trial, root)
    assert dropped and trial.schema_absent() and not trial.versions()
    before = trial.schema_versions()
    assert len(before) == 2 and {v[1]["phase"] for v in before} == {"prepared", "sql_dispatched"}
    trial.journal.witness_peer.after_response = None
    refused(trial, root)
    assert trial.schema_absent() and trial.schema_versions() == before and not trial.versions()


def test_actual_schema_ddl_rollback_never_retries_after_fault_removed(trial):
    # Explicit negative fixture: reject one product-owned DDL statement near
    # transaction completion. No application schema/table is created by setup.
    options = conninfo_to_dict(trial.database.admin_url)
    options["dbname"] = "application_db"
    with psycopg.connect(**options) as connection:
        connection.execute("""CREATE FUNCTION public.fixture_schema_failure() RETURNS event_trigger
          LANGUAGE plpgsql AS $$ BEGIN
          IF EXISTS(SELECT 1 FROM pg_event_trigger_ddl_commands()
                    WHERE object_identity='aep.application_schema_origin') THEN
            RAISE EXCEPTION 'declared schema rollback';
          END IF; END $$""")
        connection.execute(
            "CREATE EVENT TRIGGER fixture_schema_failure ON ddl_command_end WHEN TAG IN ('CREATE TABLE') EXECUTE FUNCTION public.fixture_schema_failure()"
        )
    assert trial.schema_absent()
    root = trial.provision()
    refused(trial, root)
    assert trial.schema_absent() and not trial.versions()
    before = trial.schema_versions()
    assert len(before) == 2 and {v[1]["phase"] for v in before} == {"prepared", "sql_dispatched"}
    with psycopg.connect(**options) as connection:
        connection.execute("DROP EVENT TRIGGER fixture_schema_failure")
        connection.execute("DROP FUNCTION public.fixture_schema_failure()")
    refused(trial, root)
    assert trial.schema_absent() and trial.schema_versions() == before and not trial.versions()
