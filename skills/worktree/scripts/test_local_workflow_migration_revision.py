"""Unstarted correction fixtures: real SQLite/capture, no native or legacy effects.

Migration metadata is a fixture at the already-imported Store boundary, not a
fabricated production cutover. No legacy owner or native process is invoked.
"""

import concurrent.futures
from contextlib import contextmanager
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from local_workflow import runner, workspace
from local_workflow.store import Store, StoreError, validate_plan


class MigrationRevisionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="migration-check-revision-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.directory = self.root / "runs" / "fixture"
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "app.py").write_text("original = True\n")
        (self.source / "app.py").chmod(0o600)
        self.capture = workspace.capture(self.source, self.directory)
        self.capture_path = Path(self.capture["workspace_root"]) / "capture.json"
        raw = self.capture_path.read_bytes()
        self.identity = {
            "path": str(self.capture_path),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "input_commit": self.capture["input_commit"],
            "manifest_sha256": runner.digest(self.capture["manifest"]),
        }
        self.store = Store(self.root / "state.sqlite")
        self.metadata = {
            "host": "codex",
            "run_dir": str(self.directory),
            "release": {"root": str(self.directory / "runtime"), "digest": "a" * 64},
            "capture_path": str(self.capture_path),
            "import_attempts": {"one": 1, "two": 0},
            "import_budget_evidence": {
                "one": {"budget": {"id": "old-one", "consumed": 1, "limit": 10}},
                "two": {"budget": {"id": "old-two", "consumed": 0, "limit": 10}},
            },
            "migration": {
                "receipt": str(self.root / "retained-complete.json"),
                "receipt_sha256": "b" * 64,
                "old_run": str(self.root / "retained-old-run"),
                "retained_budget_ids": ["old-one", "old-two"],
            },
        }
        self.original = validate_plan(
            {
                "schema": "local-workflow/plan-v1",
                "profile": "sdlc",
                "objective": "Preserve the original product verification criteria",
                "checks": [["python3", "original-check.py", "all"]],
                "tasks": [
                    {
                        "id": name,
                        "goal": "Implement " + name,
                        "write_paths": [name + ".py"],
                        "depends_on": [],
                        "max_attempts": 10,
                        "timeout_seconds": 30,
                        "requirements": ["REQ-fixture"],
                        "milestone": "implementation",
                        "procedures": ["sdlc-implement-plan"],
                        "checks": [["python3", "original-check.py", name]],
                    }
                    for name in ("one", "two")
                ],
            }
        )
        self.store.create_run(
            "fixture",
            "sdlc",
            str(self.source),
            self.original["objective"],
            self.original,
            self.metadata,
        )
        runner.write_json(
            self.directory / "run.json",
            {
                "schema": "local-workflow/run-v1",
                "run_id": "fixture",
                "host": "codex",
                "database": str(self.store.path),
                "release": self.metadata["release"],
            },
        )
        self.admission = self.root / "successor-reservation.json"
        self.admission.write_text(
            json.dumps({"run_id": "fixture", "original_plan": self.original})
        )
        self.frozen = {
            path: path.read_bytes()
            for path in (self.capture_path, self.directory / "run.json", self.admission)
        }

    def revised(self):
        plan = copy.deepcopy(self.original)
        plan["checks"] = [["python3", "frozen-adapter.py", "all"]]
        plan["tasks"][0]["goal"] = (
            "Implement one using the equivalent isolated verification adapter"
        )
        plan["tasks"][0]["checks"] = [["python3", "frozen-adapter.py", "one"]]
        return plan

    def revise(self, plan=None):
        return self.store.revise_migration_checks(
            "fixture", plan or self.revised(), capture_identity=self.identity
        )

    def snapshot(self):
        with self.store._connection() as connection:
            return {
                table: [
                    dict(row)
                    for row in connection.execute(
                        f"SELECT * FROM {table} WHERE run_id=?", ("fixture",)
                    )
                ]
                for table in (
                    "runs",
                    "tasks",
                    "attempts",
                    "claims",
                    "operations",
                    "dependencies",
                    "events",
                )
            }

    def assert_frozen(self):
        for path, raw in self.frozen.items():
            self.assertEqual(path.read_bytes(), raw)

    def test_revision_preserves_imported_spend_and_full_before_after_evidence(self):
        before = self.snapshot()
        result = self.revise()
        self.assertEqual(result["status"], "revised")
        run = self.store.get_run("fixture")
        self.assertEqual(run["metadata"], self.metadata)
        self.assertEqual(run["plan"], self.revised())
        self.assertEqual(run["owner_generation"], 1)
        self.assertIsNone(run["owner_id"])
        tasks = self.store.list_tasks("fixture")
        self.assertEqual([task["attempt"] for task in tasks], [1, 0])
        self.assertTrue(all(task["status"] == "pending" for task in tasks))
        after = self.snapshot()
        for table in ("attempts", "claims", "operations", "dependencies"):
            self.assertEqual(after[table], before[table])
        self.assertEqual(len(after["events"]), len(before["events"]) + 1)
        event = self.store.events("fixture")[-1]
        self.assertEqual(event["kind"], "migration_checks_revised")
        self.assertEqual(event["payload"]["old_plan"], self.original)
        self.assertEqual(event["payload"]["new_plan"], self.revised())
        self.assertEqual(event["payload"]["capture_identity"], self.identity)
        self.assertEqual(
            event["payload"]["import_budget_evidence"],
            self.metadata["import_budget_evidence"],
        )
        self.assertTrue(event["payload"]["original_intake_admission_retained"])
        self.assert_frozen()

    def test_equal_replay_is_idempotent_without_extra_event(self):
        self.revise()
        before = self.snapshot()
        self.assertEqual(self.revise()["status"], "unchanged")
        self.assertEqual(self.snapshot(), before)

    def test_expanded_authority_or_budget_changes_are_rejected_atomically(self):
        variants = []
        for key, value in (
            ("objective", "different objective"),
            ("profile", "implement"),
            ("extra_authority", True),
        ):
            plan = self.revised()
            plan[key] = value
            variants.append(plan)
        for key, value in (
            ("write_paths", ["**"]),
            ("max_attempts", 11),
            ("requirements", ["REQ-other"]),
            ("milestone", "other"),
            ("depends_on", ["two"]),
            ("timeout_seconds", 60),
            ("timeout_seconds", 30.0),
            ("procedures", ["sdlc-test-design"]),
        ):
            plan = self.revised()
            plan["tasks"][0][key] = value
            variants.append(plan)
        plan = self.revised()
        plan["tasks"].reverse()
        variants.append(plan)
        for plan in variants:
            with self.subTest(plan=plan):
                before = self.snapshot()
                with self.assertRaises(StoreError):
                    self.revise(plan)
                self.assertEqual(self.snapshot(), before)

    def test_required_checks_cannot_be_removed(self):
        for target in ("top", "task"):
            plan = self.revised()
            (plan if target == "top" else plan["tasks"][0])["checks"] = []
            with self.subTest(target=target), self.assertRaises(StoreError):
                self.revise(plan)

    def test_nonmigration_and_changed_capture_identity_are_rejected(self):
        before = self.snapshot()
        identity = {**self.identity, "path": str(self.root / "other-capture.json")}
        with self.assertRaises(StoreError):
            self.store.revise_migration_checks(
                "fixture", self.revised(), capture_identity=identity
            )
        self.assertEqual(self.snapshot(), before)
        with self.store._transaction() as connection:
            metadata = {**self.metadata, "migration": None}
            connection.execute(
                "UPDATE runs SET metadata_json=? WHERE run_id='fixture'",
                (json.dumps(metadata),),
            )
        before = self.snapshot()
        with self.assertRaisesRegex(StoreError, "imported migration"):
            self.revise()
        self.assertEqual(self.snapshot(), before)

    def test_owner_claim_denies_revision_even_without_task_attempt(self):
        self.store.claim_owner("fixture", "controller", expected_generation=1)
        before = self.snapshot()
        with self.assertRaisesRegex(StoreError, "unstarted"):
            self.revise()
        self.assertEqual(self.snapshot(), before)

    def test_equal_plan_after_owner_claim_is_not_an_eligibility_bypass(self):
        self.revise()
        self.store.claim_owner("fixture", "controller", expected_generation=1)
        before = self.snapshot()
        with self.assertRaisesRegex(StoreError, "unstarted"):
            self.revise()
        self.assertEqual(self.snapshot(), before)

    def test_actual_reservation_denies_revision_without_resetting_budget(self):
        reserved = self.store.reserve_ready("fixture", 1)[0]
        self.assertEqual(reserved["attempt"], 2)
        before = self.snapshot()
        with self.assertRaisesRegex(StoreError, "execution effects"):
            self.revise()
        self.assertEqual(self.snapshot(), before)

    def test_completed_operation_is_still_an_execution_effect(self):
        self.store.begin_operation("fixture", "observed-effect", "integration", {})
        self.store.finish_operation("fixture", "observed-effect", {"status": "blocked"})
        before = self.snapshot()
        with self.assertRaisesRegex(StoreError, "execution effects"):
            self.revise()
        self.assertEqual(self.snapshot(), before)

    def test_cancelled_run_cannot_be_revised(self):
        self.store.cancel_run("fixture")
        before = self.snapshot()
        with self.assertRaisesRegex(StoreError, "unstarted"):
            self.revise()
        self.assertEqual(self.snapshot(), before)

    def test_imported_counter_drift_is_rejected(self):
        with self.store._transaction() as connection:
            connection.execute(
                "UPDATE tasks SET attempt=0 WHERE run_id='fixture' AND task_id='one'"
            )
        before = self.snapshot()
        with self.assertRaisesRegex(StoreError, "accounting changed"):
            self.revise()
        self.assertEqual(self.snapshot(), before)

    def test_event_failure_rolls_back_both_plan_and_task_specs(self):
        before = self.snapshot()
        with patch.object(
            self.store, "_event", side_effect=RuntimeError("fixture event failure")
        ):
            with self.assertRaisesRegex(RuntimeError, "event failure"):
                self.revise()
        self.assertEqual(self.snapshot(), before)

    def test_concurrent_claim_commits_before_revision_and_fences_it(self):
        claimed_in_transaction = threading.Event()
        release_claim = threading.Event()
        revision_entered = threading.Event()
        revision_acquired = threading.Event()
        original_event = self.store._event
        # Open the existing DB before deliberately retaining its writer lock.
        # Default Store initialization can itself take a schema writer lock;
        # doing that on the releasing thread would test a fixture deadlock.
        other_store = Store(self.store.path, create=False)
        original_transaction = other_store._transaction

        @contextmanager
        def revision_transaction():
            revision_entered.set()
            with original_transaction() as connection:
                revision_acquired.set()
                yield connection

        def event(connection, run_id, kind, payload, *args):
            original_event(connection, run_id, kind, payload, *args)
            if kind == "owner_claimed":
                claimed_in_transaction.set()
                if not release_claim.wait(5):
                    raise RuntimeError("fixture owner release timeout")

        with (
            patch.object(self.store, "_event", side_effect=event),
            patch.object(other_store, "_transaction", side_effect=revision_transaction),
            concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool,
        ):
            owner = pool.submit(
                self.store.claim_owner,
                "fixture",
                "concurrent-controller",
                expected_generation=1,
            )
            try:
                self.assertTrue(claimed_in_transaction.wait(5))
                revision = pool.submit(
                    other_store.revise_migration_checks,
                    "fixture",
                    self.revised(),
                    capture_identity=self.identity,
                )
                self.assertTrue(revision_entered.wait(5))
                self.assertFalse(revision_acquired.is_set())
                self.assertFalse(revision.done())
            finally:
                release_claim.set()
            owner.result(timeout=5)
            with self.assertRaisesRegex(StoreError, "unstarted"):
                revision.result(timeout=5)
            self.assertTrue(revision_acquired.is_set())
        self.assertEqual(self.store.get_run("fixture")["plan"], self.original)
        self.assertFalse(
            any(
                event["kind"] == "migration_checks_revised"
                for event in self.store.events("fixture")
            )
        )

    def test_runner_uses_same_controller_lock_and_exact_capture_bytes(self):
        before = self.snapshot()
        with runner.file_lock(self.directory / "execute.lock"):
            with self.assertRaisesRegex(runner.RunnerError, "already executing"):
                runner.revise_migration_checks(self.directory, self.revised())
        self.assertEqual(self.snapshot(), before)
        result = runner.revise_migration_checks(self.directory, self.revised())
        self.assertEqual(result["status"], "revised")
        identity = self.store.events("fixture")[-1]["payload"]["capture_identity"]
        self.assertEqual(
            identity["sha256"],
            hashlib.sha256(self.frozen[self.capture_path]).hexdigest(),
        )
        self.assertEqual(identity["input_commit"], self.capture["input_commit"])
        self.assert_frozen()

    def test_internal_cli_amends_without_native_execution_or_release_upgrade(self):
        plan_path = self.root / "corrected-plan.json"
        plan_path.write_text(json.dumps(self.revised()))
        command = [
            sys.executable,
            "-B",
            str(Path(__file__).with_name("workflow_local.py")),
            "revise-migration-checks",
            "--run-dir",
            str(self.directory),
            "--plan",
            str(plan_path),
        ]
        outcome = subprocess.run(command, capture_output=True, text=True, timeout=30)
        self.assertEqual(outcome.returncode, 0, outcome.stderr + outcome.stdout)
        self.assertEqual(json.loads(outcome.stdout)["status"], "revised")
        self.assertFalse((self.directory / "attempts").exists())
        self.assertFalse(
            (Path(self.capture["workspace_root"]) / "task-records").exists()
        )
        self.assertIsNone(self.store.get_run("fixture")["owner_id"])
        self.assert_frozen()


if __name__ == "__main__":
    unittest.main()
