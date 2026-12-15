"""Genuine producer followed by observation; declared faults never count as repair.

Run with --assert=plain. Protected file bytes are compared only in memory and
must never enter logs, reports, hashes or assertion introspection.
"""

from __future__ import annotations

import asyncio
import copy
import dataclasses
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic

import pytest
from psycopg.rows import dict_row
from tests.fixtures.lifecycle_identity import protected
from tests.integration.test_installation_database import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_installation_database import objects as objects
from tests.integration.test_installation_database import package_resources as package_resources
from tests.integration.test_installation_database import run as initialize
from tests.integration.test_installation_database import trial as trial
from tests.integration.test_installation_database import verifier as verifier
from tests.integration.test_installation_database import verify_complete

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import installation_observation as owner
from ai_support.deployment_control.installation_database_custody import (
    InstallationDatabaseCleanupPending,
)
from ai_support.deployment_control.installation_database_io import DatabaseChildOwner
from ai_support.local_operators.common import PlatformPrimitives
from ai_support.local_operators.installation import lock_platform, read_platform

pytestmark = pytest.mark.local_network


def observe(trial, root, record_property, **changes):
    record_property("installation_observer_product_origin", str(Path(owner.__file__).resolve()))
    arguments = trial.arguments(root, **changes)
    # The shared initialization fixture selects a domain; observation is
    # deliberately limited to the application installation.
    assert arguments.pop("domain") == "application_db"

    async def execute():
        try:
            async with asyncio.timeout(450):
                return await owner.observe_original_installation(**arguments)
        finally:
            assert arguments["witness"].close(), "Supplied witness cleanup remains"

    return asyncio.run(execute())


def snapshot(trial, root):
    journal = trial.journal
    absent = trial.schema_absent()
    schema = (
        None
        if absent
        else {
            name: trial.database.observe(
                "SELECT row_to_json(t)::text FROM aep." + name + " t ORDER BY row_to_json(t)::text"
            )
            for name in ("application_migration_checksums", "application_schema_origin")
        }
    )
    ledger = '"' + trial.binding["migration_ledger"].replace('"', '""') + '"'
    return {
        "protected": {p.name: (p.read_bytes(), p.stat().st_mode) for p in root.iterdir()},
        "schema_absent": absent,
        "schema": schema,
        "ledger": None
        if absent
        else trial.database.observe(
            "SELECT version,applied_at::text FROM aep." + ledger + " ORDER BY version"
        ),
        "rows": None if absent else trial.rows(),
        "remote_head": journal.git.head(),
        "pushes": journal.git.pushes,
        "reservation": journal.witness_peer.versions(journal.key),
        "journal": journal.journal_versions(),
        "head": journal.head_versions(),
        "database": trial.versions(),
        "schema_witness": trial.schema_versions(),
        "posts": copy.deepcopy(journal.pin_posts()),
        "puts": [row for row, _ in journal.witness_peer.events if row.method == "PUT"],
    }


def rejected_unchanged(trial, root, record_property):
    before = snapshot(trial, root)
    with pytest.raises(
        owner.InstallationObservationError, match="^installation_observation_unresolved$"
    ):
        observe(trial, root, record_property)
    assert snapshot(trial, root) == before


def test_genuine_creation_then_repeated_observation_has_no_effects(trial, record_property):
    root = trial.provision()
    verify_complete(trial, root, initialize(trial, root))
    before = snapshot(trial, root)
    for _ in range(2):
        result = observe(trial, root, record_property)
        assert result.state == "observed"
        assert result.operation_id == trial.authority["operation_id"]
        assert result.implementation == "binary" and 180000 <= result.libpq_version < 190000
        assert snapshot(trial, root) == before


def test_fresh_custody_is_never_initialized_by_observation(trial, record_property):
    root = trial.provision()
    assert trial.schema_absent()
    rejected_unchanged(trial, root, record_property)
    assert trial.schema_absent()


@pytest.mark.parametrize(
    "fault",
    [
        "locator",
        "changed-locator",
        "local-reservation",
        "pin",
        "schema",
        "password",
        "authority",
        "namespace",
        "genesis",
    ],
)
def test_missing_or_changed_original_is_not_repaired(trial, record_property, fault):
    root = trial.provision()
    initialize(trial, root)
    if fault == "locator":
        (root / "journal-installation.json").unlink()
    elif fault == "changed-locator":
        locator = strict_json((root / "journal-installation.json").read_bytes())
        locator["pin_uid"] = "substituted-original-pin"
        protected(root / "journal-installation.json", canonical_json(locator))
    elif fault == "local-reservation":
        state = trial.journal.local(root)
        state["phase"] = "dispatched"
        protected(root / (trial.journal.key + ".json"), canonical_json(state))
    elif fault == "pin":
        pin = trial.journal.target.secret(trial.journal.pin_name)
        pin["metadata"]["uid"] = "different-original-uid"
        trial.journal.target.persist_secret(trial.journal.pin_name, pin)
    elif fault == "schema":
        with trial.database.connect() as connection:
            connection.execute("ALTER TABLE aep.application_schema_origin DISABLE TRIGGER USER")
            connection.execute("DELETE FROM aep.application_schema_origin")
    elif fault == "authority":
        authority = strict_json((root / "database-authority.json").read_bytes())
        authority["operation_id"] = "substituted-operation"
        protected(root / "database-authority.json", canonical_json(authority))
    elif fault == "namespace":
        target = trial.journal.target
        target.objects["/api/v1/namespaces/" + target.runtime.namespace]["metadata"]["uid"] = (
            "00000000-0000-4000-8000-000000000099"
        )
    elif fault == "genesis":
        locator = strict_json((root / "journal-installation.json").read_bytes())
        peer = trial.journal.witness_peer
        peer.observer.delete_object(
            Bucket=peer.binding.bucket,
            Key=locator["genesis_head"]["key"],
            VersionId=locator["genesis_head"]["version_id"],
        )
    else:
        protected(root / "database-password", b"invalid-observer-fixture-password")
    rejected_unchanged(trial, root, record_property)


@pytest.mark.parametrize("kind", ["reservation", "journal", "schema", "database"])
def test_nonterminal_retained_witness_is_never_advanced(trial, record_property, kind):
    root = trial.provision()
    initialize(trial, root)
    journal, peer = trial.journal, trial.journal.witness_peer
    key, rows = {
        "reservation": (peer.object_key(journal.key), peer.versions(journal.key)),
        "journal": (journal.journal_key, journal.journal_versions()),
        "schema": (trial.schema_witness_key, trial.schema_versions()),
        "database": (trial.witness_key, trial.versions()),
    }[kind]
    prepared = next(raw for _, record, _, raw in rows if record["phase"] == "prepared")
    # Explicit fixture rollback fault; never qualify independent retention from it.
    peer.observer.put_object(Bucket=peer.binding.bucket, Key=key, Body=prepared)
    rejected_unchanged(trial, root, record_property)


def test_progressed_rows_and_new_head_are_preserved(trial, record_property):
    root = trial.provision()
    initialize(trial, root)
    # Declared synthetic journal setup. Keep every guard enabled and use the
    # canonical audit -> outbox -> head transition. This proves preservation
    # only, never enrollment, external publication or current-prefix validity.
    journal = PlatformPrimitives()
    journal.scope = trial.journal.scope
    with trial.database.connect() as connection:
        connection.row_factory = dict_row
        lock_platform(connection, journal.scope.key())
        anchor = read_platform(connection, journal.scope.key(), for_update=True)
        journal._actor = connection.execute("SELECT session_user AS actor").fetchone()["actor"]
        journal._event(
            connection, anchor, "factor.result", "synthetic-observer-progression", outcome="denied"
        )
        progressed = read_platform(connection, journal.scope.key())
        assert progressed["sequence"] == 1 and progressed["head_sha256"] != "0" * 64
    rows = trial.journal.head_versions()
    advanced = copy.deepcopy(rows[-1][1])
    advanced.update(sequence=1, revision=2, event_sha256=progressed["head_sha256"])
    peer = trial.journal.witness_peer
    peer.observer.put_object(
        Bucket=peer.binding.bucket,
        Key=trial.journal.binding.head_key(trial.journal.scope),
        Body=canonical_json(advanced),
    )
    before = snapshot(trial, root)
    assert observe(trial, root, record_property).state == "observed"
    assert snapshot(trial, root) == before


@pytest.mark.parametrize("cutoff", ["cancel", "expiry", "deadline", "locator", "authority"])
def test_success_withheld_when_final_custody_gate_changes(
    trial, record_property, monkeypatch, cutoff
):
    root = trial.provision()
    initialize(trial, root)
    actual = owner._Observation.observe
    boundary = []

    async def interrupted(session):
        result = await actual(session)
        if cutoff == "cancel":
            session.journal.cancel.set()
        elif cutoff == "expiry":
            session.journal.target = dataclasses.replace(
                session.journal.target, expires_at=datetime.now(UTC) - timedelta(seconds=1)
            )
        elif cutoff == "deadline":
            session.journal.end = session.end = monotonic() - 1
        else:
            path = root / (
                "journal-installation.json" if cutoff == "locator" else "database-authority.json"
            )
            protected(path, b"declared-custody-drift")
        boundary.append(snapshot(trial, root))
        return result

    monkeypatch.setattr(owner._Observation, "observe", interrupted)
    with pytest.raises(owner.InstallationObservationError):
        observe(trial, root, record_property)
    assert len(boundary) == 1 and snapshot(trial, root) == boundary[0]


def test_uncertain_cleanup_retains_concrete_owner_and_withholds_success(
    trial, record_property, monkeypatch
):
    root = trial.provision()
    initialize(trial, root)
    before = snapshot(trial, root)
    actual = DatabaseChildOwner.close
    uncertain = True

    def withheld(child):
        quiet = actual(child)
        # Declared lost cleanup confirmation, after actual child cleanup.
        return quiet and not uncertain

    monkeypatch.setattr(DatabaseChildOwner, "close", withheld)
    with pytest.raises(InstallationDatabaseCleanupPending) as error:
        observe(trial, root, record_property)
    assert type(error.value.owner.sql) is DatabaseChildOwner
    assert not asyncio.run(error.value.owner.close())
    uncertain = False
    assert asyncio.run(error.value.owner.close())
    assert snapshot(trial, root) == before
