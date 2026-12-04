"""Paired publication after a real disposable migration, without old owners."""

from __future__ import annotations

import json
import hashlib
import os
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest import mock

import test_local_workflow_legacy as migration_fixtures
from local_workflow import legacy
from local_workflow.project_store import _SCHEMA, _RECOVERY_SCHEMA
import workflow_publication as publication
from workflow_state import WorkflowError, read, write

SPECS = Path(__file__).resolve().parents[2] / "maintain-project-specs/scripts"
sys.path.insert(0, str(SPECS))
from project_specs_lib.contracts import canonical_document  # noqa: E402
from project_specs_lib.transaction import publish_spec_pair  # noqa: E402
from test_project_specs_transaction import REQUIREMENTS, DESIGN  # noqa: E402


class MigratedPublicationTests(unittest.TestCase):
    def setUp(self):
        fixture = migration_fixtures.MigrationTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        self.project, self.run = fixture.project, fixture.run
        self.project_state = fixture.root / "project-state"
        environment = mock.patch.dict(os.environ, {
            "CODEX_HOME": str(fixture.home),
            "LOCAL_WORKFLOW_STATE_HOME": str(self.project_state),
        })
        environment.start()
        self.addCleanup(environment.stop)
        original = read(self.run / "run.json")
        self.common = self.project / ".git"
        write(self.run / "run.json", {**original, "git_common_dir": str(self.common)})
        fixture.refreeze(self.run / "run.json")
        prepared = fixture.prepared()
        self.receipt = legacy.cutover(prepared, fixture.observation(prepared))
        self.receipt_path = Path(self.receipt["receipt"])
        self.registry = publication.registry_path(self.project)
        write(self.registry, {
            "schema": publication.SCHEMA, "run_dir": str(self.run),
            "execution_id": "SLICE-001", "selected_project": str(self.project),
            "owner": "agentic-sdlc",
        })

    def guard(self, project=None, **kwargs):
        return publication.publication_guard(
            project or self.project, objective_sha256=kwargs.get("objective"),
            basis_sha256=kwargs.get("basis"),
        )

    def replacement(self, state="paused", item_state="blocked"):
        identity = "b" * 64
        key = hashlib.sha256(os.fsencode(str(self.project))).hexdigest()
        pointer = self.project_state / "projects" / key / "current.json"
        directory = pointer.parent / "objectives" / identity
        database = directory / "project.sqlite"
        config = {
            "schema": "local-workflow/project-v1", "project_root": str(self.project),
            "project_id": identity, "database": str(database),
        }
        write(pointer, {"objective_id": identity})
        write(directory / "project.json", config)
        connection = sqlite3.connect(database)
        connection.executescript(_SCHEMA + _RECOVERY_SCHEMA)
        connection.execute("PRAGMA application_id=1280790594")
        connection.execute("PRAGMA user_version=1")
        connection.execute("INSERT INTO project VALUES(1,?,?,?,NULL,NULL,0,0,0)",
                           (json.dumps(config), "[]", state))
        connection.execute("INSERT INTO items VALUES('item',0,'{}',?,NULL,NULL,NULL,0,0)", (item_state,))
        connection.commit()
        connection.close()
        database.chmod(0o600)
        return database, pointer

    def test_fresh_nonworker_publishes_real_pair_without_legacy_owner(self):
        originals = {str(path): path.read_bytes() for path in (
            self.run / "run.json", self.receipt_path, self.registry,
            self.run / "continuation/current.json",
        )}
        with (
            mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "fresh-authorized-lead"}),
            mock.patch.dict(sys.modules, {"sqlite3": None}),
            mock.patch("workflow_hq.require_execution_ready", side_effect=AssertionError("old owner")),
            mock.patch.object(publication, "validate_run", side_effect=AssertionError("old proof graph")),
        ):
            result = publish_spec_pair(
                self.project,
                requirements_candidate=canonical_document("requirements", REQUIREMENTS),
                design_candidate=canonical_document("design", DESIGN),
                expected_git_head=self.fixture.commit,
                expected_requirements_sha256="absent", expected_design_sha256="absent",
                operation_id="migrated-publication",
            )
        self.assertNotIn("workflow_identity", result)
        self.assertTrue((self.project / "docs/requirements.md").is_file())
        self.assertTrue((self.project / "docs/design.md").is_file())
        self.assertEqual(originals, {name: Path(name).read_bytes() for name in originals})

    def test_former_worker_and_missing_native_are_denied(self):
        worker = "former-worker"
        write(self.run / "execution/SLICE-001/tasks/WAVE-001/TASK-001.json", {
            "worker_session_hash": "a" * 64,
            "worker_session_hash_history": [migration_fixtures.sha(worker.encode())],
        })
        for native in (worker, ""):
            with self.subTest(native=native), mock.patch.dict(os.environ, {"CODEX_THREAD_ID": native}):
                with self.assertRaises(WorkflowError):
                    with self.guard():
                        self.fail("worker granted publication")

    def test_partial_or_stale_migration_is_denied(self):
        original = (self.run / "run.json").read_bytes()
        for changes in ({"fence": None}, {"status": "running"}, {"migration": {}},
                        {"project_root": str(self.fixture.root / "other")}):
            with self.subTest(changes=changes):
                write(self.run / "run.json", {**json.loads(original), **changes})
                with self.assertRaises(WorkflowError):
                    with self.guard():
                        self.fail("partial fence granted publication")
        (self.run / "run.json").write_bytes(original)
        receipt = read(self.receipt_path)
        write(self.receipt_path, {**receipt, "run_sha256": "0" * 64})
        with self.assertRaises(WorkflowError):
            with self.guard():
                self.fail("stale receipt granted publication")

    def test_bound_old_workflow_digests_remain_invalid(self):
        for identity in ({"objective": "a" * 64}, {"basis": "b" * 64}):
            with self.subTest(identity=identity), self.assertRaises(WorkflowError):
                with self.guard(**identity):
                    self.fail("old workflow authority transferred")

    def test_registry_and_migration_proof_are_rechecked_before_each_write(self):
        originals = {path: path.read_bytes() for path in (self.registry, self.receipt_path)}
        for path in originals:
            with self.subTest(path=path), self.guard() as recheck:
                value = read(path)
                write(path, {**value, "changed_during_publication": True})
                with self.assertRaises(WorkflowError):
                    recheck()
            path.write_bytes(originals[path])

    def test_active_nonmigrated_run_still_uses_old_recovery_guard(self):
        run = read(self.run / "run.json")
        run.pop("migration")
        run.update(status="running", fence=None)
        write(self.run / "run.json", run)
        with mock.patch("workflow_hq.require_execution_ready", side_effect=WorkflowError(
            "RECOVERY_REQUIRED", "original active guard",
        )) as original:
            with self.assertRaisesRegex(WorkflowError, "original active guard"):
                with self.guard():
                    self.fail("active legacy run bypassed")
            original.assert_called_once_with(self.run)

    def test_paused_replacement_is_read_only_and_rechecked(self):
        database, pointer = self.replacement()
        paths = (database, pointer, database.parent / "project.json")
        original = {p: p.read_bytes() for p in paths}
        with self.guard() as recheck:
            recheck()
            self.assertEqual({p: p.read_bytes() for p in paths}, original)
            connection = sqlite3.connect(database)
            connection.execute("UPDATE project SET state='active'")
            connection.commit()
            connection.close()
            with self.assertRaisesRegex(WorkflowError, "not paused or completed"):
                recheck()
        self.assertTrue(pointer.is_file())

    def test_registered_wal_state_and_persistent_artifact_preservation(self):
        database, pointer = self.replacement()
        writer = sqlite3.connect(database)
        self.addCleanup(writer.close)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("UPDATE project SET state='completed'")
        writer.commit()
        paths = (database, Path(str(database) + "-wal"),
                 pointer, database.parent / "project.json")
        # Original strict SHM equality failed: SQLite read-only connections may
        # change SHM read marks. That ephemeral coordination is not a database
        # or WAL write; retain the actual persistent-state boundary here.
        Path(str(database) + "-shm").chmod(0o600)
        for p in paths:
            p.chmod(0o600)
        original = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
        with self.guard() as recheck:
            recheck()
        self.assertEqual({p: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}, original)
        writer.execute("UPDATE project SET state='active'")
        writer.commit()
        with self.assertRaisesRegex(WorkflowError, "not paused or completed"):
            with self.guard():
                self.fail("current WAL state was ignored")

    def test_active_uncertain_or_unfinished_replacement_is_denied(self):
        database, _ = self.replacement()
        cases = [("active", "blocked", None), ("paused", "planning", None),
                 ("paused", "running", None), ("paused", "unknown", None),
                 ("paused", "blocked", "pending")]
        for state, item_state, amendment in cases:
            with self.subTest(state=state, item=item_state, amendment=amendment):
                connection = sqlite3.connect(database)
                connection.execute("UPDATE project SET state=?", (state,))
                connection.execute("UPDATE items SET state=?", (item_state,))
                if amendment:
                    connection.execute("INSERT INTO amendments VALUES('amendment',?,'{}',0,0)", (amendment,))
                connection.commit()
                connection.close()
                with self.assertRaises(WorkflowError):
                    with self.guard():
                        self.fail("replacement work bypassed")

    def test_missing_registered_database_and_sqlite_are_not_absence(self):
        database, _ = self.replacement()
        with mock.patch.dict(sys.modules, {"sqlite3": None}), self.assertRaises(WorkflowError):
            with self.guard():
                self.fail("missing driver bypassed")
        database.unlink()
        with self.assertRaises(WorkflowError):
            with self.guard():
                self.fail("missing registered database bypassed")

    def test_native_changes_and_late_registration_fail_cas(self):
        with self.guard() as recheck, mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "another-lead"}):
            with self.assertRaisesRegex(WorkflowError, "changed during publication"):
                recheck()
        with self.guard() as recheck:
            self.replacement()
            with self.assertRaisesRegex(WorkflowError, "changed during publication"):
                recheck()

    def test_index_pointer_receipt_flags_and_journal_remain_bound(self):
        paths = (self.run.parent / "project.json", self.run.parent / "active-run.json",
                 self.receipt_path, self.receipt_path.parent / "cutover.json")
        for path in paths:
            original = path.read_bytes()
            with self.subTest(path=path), self.guard() as recheck:
                write(path, {**read(path), "changed_during_publication": True})
                with self.assertRaises(WorkflowError):
                    recheck()
            path.write_bytes(original)
        write(self.receipt_path, {**read(self.receipt_path), "acceptance_credit": True})
        with self.assertRaises(WorkflowError):
            with self.guard():
                self.fail("migration acceptance credit invented")

    def test_foreign_logical_project_is_denied(self):
        foreign = self.project / "foreign"
        foreign.mkdir()
        with self.assertRaises(WorkflowError):
            publication._migration_snapshot(foreign, self.registry, read(self.registry), None, None)


if __name__ == "__main__":
    unittest.main()
