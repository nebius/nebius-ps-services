"""Genuine signed originals and fixed domain SQL custody; fixture setup is separate.

Run from an ordinary installed wheel with --assert=plain. Fault injection is
declared per test and never counted as ordinary producer success.
"""

import asyncio
import copy
import os
import threading
from pathlib import Path

import pytest
from tests.fixtures.installation_database import (
    CommitReplyProxy,
    observed_database_children,
    original_database_fixture,
)
from tests.integration.test_installation_database import execute, refused, run
from tests.integration.test_installation_originals import package_resources as package_resources
from tests.integration.test_installation_originals import verifier as verifier
from tests.integration.test_workspace_custody_s3 import objects as objects
from tests.unit.test_installation_preview import (
    current_package_resources as current_package_resources,
)

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.installation_database import (
    InstallationDatabaseError,
    OriginalDatabaseObservation,
)
from ai_support.local_operators.journal import InstallationLocator, digest

pytestmark = pytest.mark.local_network


@pytest.fixture(params=["knowledge_db", "memory_db"])
def trial(request, tmp_path, monkeypatch, record_property):
    wheel = os.environ.get("AEP_TEST_MIGRATION_WHEEL")
    if not wheel:
        pytest.skip("Explicit ordinary application wheel required")
    tools = request.getfixturevalue("verifier")
    request.getfixturevalue("package_resources")
    storage = request.getfixturevalue("objects")
    with (
        observed_database_children(monkeypatch),
        original_database_fixture(
            tmp_path,
            storage,
            monkeypatch,
            record_property,
            tools,
            application_wheel=Path(wheel).resolve(strict=True).read_bytes(),
            domain=request.param,
        ) as value,
    ):
        yield value


def rows(trial):
    return trial.database.observe(
        "SELECT origin,origin_bytes,origin_sha256,pin_record,pin_record_bytes,pin_record_sha256 "
        "FROM aep.domain_installation_originals",
        domain=trial.profile.domain,
    )


def verify_complete(trial, root, result):
    assert result.state == "present" and result.operation_id == trial.authority["operation_id"]
    assert result.implementation == "binary" and 180000 <= result.libpq_version < 190000
    locator = InstallationLocator((root / "journal-installation.json").read_bytes())
    trial.journal.observed_journal(root, locator)
    origin = trial.expected_origin(locator.values())
    pin = {"pin": trial.journal.planned_pin, "installation": locator.values()}
    raw, pin_raw = canonical_json(origin), canonical_json(pin)
    assert rows(trial) == [(origin, raw, digest(raw), pin, pin_raw, digest(pin_raw))]
    manifest = strict_json(trial.migration_manifest)
    authority = trial.schema_authority
    schema_origin = {
        "format": trial.profile.format("schema-origin"),
        "domain": trial.profile.domain,
        "authority_sha256": digest(canonical_json(authority)),
        "database_origin_sha256": digest(raw),
        **{
            key: authority[key]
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
        "target_version": 2,
        "postconditions_version": 1,
    }
    schema_raw = canonical_json(schema_origin)
    assert trial.database.observe(
        "SELECT origin,origin_bytes,origin_sha256 FROM aep.domain_schema_origin",
        domain=trial.profile.domain,
    ) == [(schema_origin, schema_raw, digest(schema_raw))]
    assert trial.database.observe(
        "SELECT version,checksum FROM aep.domain_migration_checksums ORDER BY version",
        domain=trial.profile.domain,
    ) == [(u["version"], u["checksum"]) for u in manifest["units"]]
    assert trial.database.observe(
        "SELECT to_regclass('aep.local_platforms'),to_regclass('aep.local_journal_pins')",
        domain=trial.profile.domain,
    ) == [(None, None)]
    for versions, namespace in (
        (trial.versions(), "database"),
        (trial.schema_versions(), "schema"),
    ):
        assert len(versions) == 3
        assert {record["phase"] for _, record, _, _ in versions} == {
            "prepared",
            "sql_dispatched",
            "complete",
        }
        for _, record, _, witness_raw in versions:
            assert record["format"] == trial.profile.format(namespace + "-witness")
            assert record["domain"] == trial.profile.domain and witness_raw == canonical_json(
                record
            )
            assert record["origin" if namespace == "database" else "database_origin"] == origin
    assert all(
        record["schema"]["origin"] == schema_origin for _, record, _, _ in trial.schema_versions()
    )
    return rows(trial), trial.versions(), trial.schema_versions()


def test_genuine_creation_phase_separation_and_exact_replay(trial):
    root = trial.provision()
    assert trial.schema_absent()
    phase_rows = []

    def observe_phase(request, response):
        if (
            request.key == trial.schema_witness_key
            and request.method == "PUT"
            and request.phase == "complete"
        ):
            assert response.status == 200
            phase_rows.append(rows(trial))
        return response

    trial.journal.witness_peer.after_response = observe_phase
    first = run(trial, root)
    assert phase_rows == [[]]
    before = verify_complete(trial, root, first)
    assert run(trial, root) == first
    assert verify_complete(trial, root, first) == before
    other = "memory_db" if trial.profile.domain == "knowledge_db" else "knowledge_db"
    assert (
        trial.database.observe("SELECT 1 FROM pg_namespace WHERE nspname='aep'", domain=other) == []
    )
    assert (
        trial.database.observe(
            "SELECT 1 FROM pg_namespace WHERE nspname='aep'", domain="application_db"
        )
        == []
    )


def test_two_custodian_workspaces_share_one_actual_original(trial):
    roots = [trial.provision("first"), trial.provision("second")]
    arguments = [trial.arguments(root) for root in roots]

    async def compete():
        return await asyncio.gather(
            *(execute(value) for value in arguments), return_exceptions=True
        )

    results = asyncio.run(compete())
    assert any(type(value) is OriginalDatabaseObservation for value in results)
    assert all(
        type(value) in {OriginalDatabaseObservation, InstallationDatabaseError} for value in results
    )
    for root in roots:
        verify_complete(trial, root, run(trial, root))
    for key in (trial.witness_key, trial.schema_witness_key):
        assert (
            sum(
                request.key == key
                and request.method == "PUT"
                and request.phase == "sql_dispatched"
                and status == 200
                for request, status in trial.journal.witness_peer.events
            )
            == 1
        )


@pytest.mark.parametrize(
    "fault", ["domain", "binding", "recovery", "schema_catalog", "operation", "unknown"]
)
def test_supplied_domain_original_mismatch_refuses_before_effects(trial, fault):
    authority = copy.deepcopy(trial.authority)
    if fault == "domain":
        authority["domain"] = "application_db"
    elif fault == "binding":
        authority["binding_sha256"] = "f" * 64
    elif fault == "recovery":
        authority["identity"]["recovery_generation"] = "different-generation"
    elif fault == "operation":
        authority["operation_id"] = trial.journal.journal_authority["operation_id"]
    elif fault == "unknown":
        authority["unknown"] = True
    root = trial.provision(authority=authority)
    if fault == "schema_catalog":
        schema = copy.deepcopy(trial.schema_authority)
        schema["migration_artifact_id"] = "schema:application-migrations"
        (root / trial.profile.file("schema-authority")).write_bytes(canonical_json(schema))
    refused(trial, root)
    assert trial.schema_absent() and not trial.versions() and not trial.schema_versions()
    assert not trial.journal.pin_posts() and trial.journal.git.pushes == 0


@pytest.mark.parametrize("kind", ["schema", "database"])
def test_lost_dispatch_ack_is_observation_only_on_replay(trial, kind):
    root = trial.provision()
    key = trial.schema_witness_key if kind == "schema" else trial.witness_key
    dropped = False

    def lose(request, response):
        nonlocal dropped
        if (
            request.key == key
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
    assert dropped
    trial.journal.witness_peer.after_response = None
    before = trial.versions(), trial.schema_versions()
    refused(trial, root)
    assert (trial.versions(), trial.schema_versions()) == before
    assert trial.schema_absent() if kind == "schema" else rows(trial) == []


@pytest.mark.parametrize("operation", ["domain_schema", "domain_anchor"])
def test_commit_reply_loss_requires_fresh_exact_readback(trial, operation):
    with CommitReplyProxy(trial.database, operation=operation) as proxy:
        trial.authority["target"]["port"] = proxy.port
        root = trial.provision()
        first = run(trial, root)
        verify_complete(trial, root, first)
        assert proxy.committed.is_set() and proxy.matched_commits == proxy.dropped == 1
        assert run(trial, root) == first and proxy.matched_commits == 1


def test_cancel_after_database_dispatch_never_creates_on_replay(trial):
    root, entered = trial.provision(), threading.Event()
    peer = trial.journal.witness_peer

    def hold(request, response):
        if (
            request.key == trial.witness_key
            and request.method == "PUT"
            and request.phase == "sql_dispatched"
        ):
            assert response.status == 200
            entered.set()
            assert peer.release.wait(10)
        return response

    peer.after_response = hold

    async def cancel():
        task = asyncio.create_task(execute(trial.arguments(root)))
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
    assert rows(trial) == []
    before = trial.versions()
    refused(trial, root)
    assert rows(trial) == [] and trial.versions() == before
