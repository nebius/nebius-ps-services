"""Disposable project state: concurrent admission, immutable batches and controls."""

from __future__ import annotations

import concurrent.futures
from contextlib import closing, contextmanager
import copy
import math
from pathlib import Path
import sqlite3
import stat
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from local_workflow.project_store import ProjectStore, ProjectStoreError


def plan(task_id="task"):
    return {
        "tasks": [
            {
                "id": task_id,
                "goal": "Implement accepted scope",
                "write_paths": ["src/**"],
                "max_attempts": 3,
            }
        ],
        "checks": [["python3", "-m", "unittest"]],
    }


def item(identifier, dependencies=(), *, frozen=False, budgets=None):
    result = {
        "id": identifier,
        "goal": "Deliver " + identifier,
        "dependencies": list(dependencies),
        "write_paths": ["src/**"],
        "requirements": ["REQ-096"],
        "milestone": "delivery",
        "task_budgets": budgets or {},
    }
    if frozen:
        result["plan"] = plan()
    return result


class ProjectStoreTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="local-project-store-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.path = self.root / "project.sqlite"
        self.store = ProjectStore(self.path)
        self.config = {
            "project_id": "project",
            "project_root": str(self.root / "source"),
            "host": "codex",
            "profile": "sdlc",
            "objective": "Accepted objective",
            "max_workers": 8,
        }

    def admit(self, items=None):
        return self.store.admit(self.config, items or [item("a")])

    def deliver(self, identifier="a"):
        current = next(row for row in self.store.items() if row["id"] == identifier)
        if current["plan"] is None:
            self.store.claim_item(identifier)
            self.store.set_plan(identifier, plan())
        self.store.bind_run(identifier, str(self.root / ("run-" + identifier)))
        return self.store.finish_item(identifier, "delivered")

    def test_idempotent_admission_retains_raw_specs_and_rejects_different_objective(
        self,
    ):
        backlog = [item("a", budgets={"task": "original-budget"}), item("b", ("a",))]
        first = self.admit(backlog)
        self.assertEqual(
            self.store.admit(copy.deepcopy(self.config), copy.deepcopy(backlog)), first
        )
        self.assertEqual([row["spec"] for row in self.store.items()], backlog)
        self.assertEqual([row["id"] for row in self.store.items()], ["a", "b"])
        for config, items in (
            ({**self.config, "objective": "different"}, backlog),
            (self.config, list(reversed(backlog))),
            (self.config, [item("a")]),
        ):
            with self.assertRaises(ProjectStoreError):
                self.store.admit(config, items)
        with self.store._connection() as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM events").fetchone()[0], 1
            )

    def test_dag_and_input_validation_is_atomic(self):
        invalid = (
            [item("a", ("missing",))],
            [item("a", ("a",))],
            [item("a", ("b",)), item("b", ("a",))],
            [item("a"), item("a")],
            [{**item("a"), "write_paths": ["../outside"]}],
            [{**item("a"), "value": math.nan}],
        )
        for backlog in invalid:
            with self.subTest(backlog=backlog), self.assertRaises(ProjectStoreError):
                self.admit(backlog)
        with self.assertRaises(ProjectStoreError):
            self.store.project()
        for config in (
            {**self.config, "max_workers": True},
            {**self.config, "max_workers": 9},
            {**self.config, "host": []},
            {**self.config, "project_root": "relative"},
        ):
            with self.subTest(config=config), self.assertRaises(ProjectStoreError):
                self.store.admit(config, [item("a")])
        self.admit()

    def test_original_budget_cannot_move_or_be_assigned_to_two_batches(self):
        with self.assertRaises(ProjectStoreError):
            self.admit(
                [
                    item("a", budgets={"task": "original"}),
                    item("b", budgets={"task": "original"}),
                ]
            )
        with self.assertRaises(ProjectStoreError):
            self.admit([item("a", budgets={"task": "original", "second": "original"})])
        self.admit(
            [item("a", budgets={"task": "one"}), item("b", budgets={"task": "two"})]
        )
        self.store.claim_item("a")
        with self.assertRaises(ProjectStoreError):
            self.store.set_plan("a", plan("renamed"))
        self.store.set_plan("a", plan())

    def test_planning_claim_race_has_one_winner(self):
        self.admit()
        barrier = threading.Barrier(8)

        def claim(_):
            store = ProjectStore(self.path, create=False)
            barrier.wait()
            return store.claim_item("a")

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
            outcomes = list(executor.map(claim, range(8)))
        self.assertEqual(sum(row is not None for row in outcomes), 1)
        self.assertEqual(self.store.items()[0]["planning_attempts"], 1)

    def test_duplicate_concurrent_creation_and_admission_is_one_project(self):
        path = self.root / "concurrent.sqlite"
        barrier = threading.Barrier(6)

        def admit(_):
            barrier.wait()
            return ProjectStore(path).admit(self.config, [item("a")])

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
            outcomes = list(executor.map(admit, range(6)))
        self.assertTrue(all(row == outcomes[0] for row in outcomes))
        with ProjectStore(path)._connection() as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM events").fetchone()[0], 1
            )

    def test_dependencies_wait_while_independent_items_continue(self):
        self.admit([item("a"), item("b", ("a",)), item("c")])
        self.assertIsNone(self.store.claim_item("b"))
        self.store.claim_item("a")
        self.store.finish_item("a", "blocked", "real blocker")
        self.assertIsNotNone(self.store.claim_item("c"))
        self.assertIsNone(self.store.claim_item("b"))
        self.store.finish_item("a", "pending", "reconciled planning")
        self.deliver("a")
        self.assertIsNotNone(self.store.claim_item("b"))

    def test_plan_is_immutable_and_one_run_binding_survives_block_or_unknown(self):
        self.admit()
        with self.assertRaises(ProjectStoreError):
            self.store.set_plan("a", plan())
        self.store.claim_item("a")
        accepted = self.store.set_plan("a", plan())
        self.assertEqual(self.store.set_plan("a", plan()), accepted)
        changed = plan()
        changed["tasks"][0]["max_attempts"] = 4
        with self.assertRaises(ProjectStoreError):
            self.store.set_plan("a", changed)
        run_dir = str(self.root / "run")
        bound = self.store.bind_run("a", run_dir)
        self.assertEqual(self.store.bind_run("a", run_dir), bound)
        self.store.finish_item("a", "unknown", "owned invocation unresolved")
        reopened = ProjectStore(self.path)
        self.assertEqual(reopened.items()[0]["state"], "unknown")
        self.assertIsNone(reopened.claim_item("a"))
        with self.assertRaises(ProjectStoreError):
            reopened.bind_run("a", str(self.root / "new-run"))
        with self.assertRaises(ProjectStoreError):
            reopened.finish_item("a", "pending", "reset")
        reopened.finish_item("a", "running", "reconciled same run")
        delivered = reopened.finish_item("a", "delivered")
        self.assertEqual(reopened.finish_item("a", "delivered"), delivered)
        with self.assertRaises(ProjectStoreError):
            reopened.finish_item("a", "running")

    def test_preplanned_items_do_not_spend_planning_attempts_and_run_ids_are_unique(
        self,
    ):
        self.admit([item("a", frozen=True), item("b", frozen=True)])
        self.assertEqual(
            [row["state"] for row in self.store.items()], ["ready", "ready"]
        )
        self.assertIsNone(self.store.claim_item("a"))
        directory = str(self.root / "run")
        self.store.bind_run("a", directory)
        with self.assertRaises(ProjectStoreError):
            self.store.bind_run("b", directory)
        self.assertEqual(self.store.items()[0]["planning_attempts"], 0)

    def test_planning_restart_preserves_three_attempt_limit(self):
        self.admit()
        for number in range(1, 4):
            self.assertEqual(self.store.claim_item("a")["planning_attempts"], number)
            reopened = ProjectStore(self.path)
            self.assertEqual(reopened.items()[0]["state"], "planning")
            self.assertIsNone(reopened.claim_item("a"))
            reopened.finish_item("a", "pending", "interrupted_planning")
        self.assertIsNone(self.store.claim_item("a"))
        row = self.store.items()[0]
        self.assertEqual(
            (row["state"], row["planning_attempts"], row["reason"]),
            ("blocked", 3, "planning_budget_exhausted"),
        )

    def test_pause_cancel_and_completion_override_new_admissions(self):
        self.admit([item("a"), item("b", frozen=True)])
        self.store.set_state("paused")
        self.assertIsNone(self.store.claim_item("a"))
        with self.assertRaises(ProjectStoreError):
            self.store.bind_run("b", str(self.root / "run-b"))
        self.store.set_state("active")
        with self.assertRaises(ProjectStoreError):
            self.store.set_state("completed")
        self.deliver("a")
        self.deliver("b")
        self.store.set_state("completed")
        with self.assertRaises(ProjectStoreError):
            self.store.set_state("active")
        other = ProjectStore(self.root / "cancelled.sqlite")
        other.admit(self.config, [item("a")])
        other.set_state("cancelled")
        self.assertIsNone(other.claim_item("a"))
        with self.assertRaises(ProjectStoreError):
            other.set_state("active")

    def test_resource_wait_does_not_advance_product_progress_or_attempts(self):
        before = self.admit()
        first = self.store.record_wait("cpu busy", 1234)
        self.assertEqual(self.store.record_wait("cpu busy", 1234), first)
        self.store.event("observer_tick", {"available": True})
        status = self.store.status()
        self.assertEqual(status["last_progress_at"], before["last_progress_at"])
        self.assertEqual(status["counts"]["pending"], 1)
        self.assertEqual(status["items"][0]["planning_attempts"], 0)
        self.assertEqual(
            (status["wait_reason"], status["next_check"]), ("cpu busy", 1234)
        )
        self.assertIsNone(self.store.clear_wait()["next_check"])
        for invalid in (True, math.nan, math.inf, -1, 10**1000):
            with self.assertRaises(ProjectStoreError):
                self.store.record_wait("bad timestamp", invalid)

    def test_status_does_not_read_events_or_frozen_backlog_even_with_large_history(
        self,
    ):
        self.admit()
        with self.store._connection() as connection:
            connection.executemany(
                "INSERT INTO events(kind,payload_json,created_at) VALUES('old','{}',0)",
                (() for _ in range(5000)),
            )
        original = self.store._connection
        reads = []

        @contextmanager
        def current_only():
            with original() as connection:

                def authorize(action, table, column, _database, _source):
                    if action == sqlite3.SQLITE_READ:
                        reads.append((table, column))
                        if table == "events" or column in {
                            "backlog_json",
                            "spec_json",
                            "plan_json",
                        }:
                            return sqlite3.SQLITE_DENY
                    return sqlite3.SQLITE_OK

                connection.set_authorizer(authorize)
                yield connection

        with mock.patch.object(self.store, "_connection", current_only):
            self.assertEqual(self.store.status()["counts"]["pending"], 1)
        self.assertTrue(reads)

    def test_database_privacy_schema_and_create_false(self):
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        with self.store._connection() as connection:
            self.assertEqual(
                connection.execute("PRAGMA journal_mode").fetchone()[0], "wal"
            )
            self.assertEqual(connection.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        missing = self.root / "missing.sqlite"
        with self.assertRaises(ProjectStoreError):
            ProjectStore(missing, create=False)
        self.assertFalse(missing.exists())
        self.path.chmod(0o644)
        with self.assertRaises(ProjectStoreError):
            self.store.status()
        self.path.chmod(0o600)
        alias = self.root / "alias.sqlite"
        alias.symlink_to(self.path)
        with self.assertRaises(ProjectStoreError):
            ProjectStore(alias)
        foreign = self.root / "foreign.sqlite"
        with closing(sqlite3.connect(foreign)) as connection:
            connection.execute("CREATE TABLE foreign_data(value TEXT)")
            connection.commit()
        foreign.chmod(0o600)
        before = foreign.read_bytes()
        with self.assertRaises(ProjectStoreError):
            ProjectStore(foreign)
        self.assertEqual(foreign.read_bytes(), before)


class AmendmentTests(unittest.TestCase):
    setUp = ProjectStoreTests.setUp
    admit = ProjectStoreTests.admit

    def prepare(self):
        self.admit([item("a", frozen=True)])
        self.store.bind_run("a", str(self.root / "run-a"))
        self.store.finish_item("a", "blocked", "retained failure")
        self.store.set_state("blocked")
        current = self.store.items()[0]
        revised = copy.deepcopy(current["plan"])
        revised["tasks"][0]["write_paths"].append("tests/regression.py")
        spec = copy.deepcopy(current["spec"])
        spec["write_paths"].append("tests/regression.py")
        spec["plan"] = revised
        return {
            "expected_config": self.config,
            "expected_item": current,
            "replacement_config": self.config,
            "replacement_spec": spec,
            "replacement_plan": revised,
            "reason": "authorized causal test scope",
        }

    def test_journal_fences_then_preserves_binding_and_duplicate(self):
        request = self.prepare()
        original = request["expected_item"]
        self.store.begin_amendment("fix", **request)
        reopened = ProjectStore(self.path, create=False)
        with self.assertRaisesRegex(ProjectStoreError, "reconciliation"):
            reopened.require_ready()
        reopened.apply_amendment("fix")
        with self.assertRaises(ProjectStoreError):
            reopened.set_state("active")
        reopened.finish_amendment("fix")
        reopened.require_ready()
        current = reopened.items()[0]
        self.assertEqual(current["run_dir"], original["run_dir"])
        self.assertEqual(current["planning_attempts"], original["planning_attempts"])
        self.assertEqual(reopened.project()["state"], "active")
        self.assertEqual(
            reopened.begin_amendment("fix", **request)["state"], "complete"
        )
        self.assertEqual(
            reopened.amendment("fix")["payload"]["expected_item"]["reason"],
            "retained failure",
        )

    def test_pause_after_prepare_survives_completion(self):
        request = self.prepare()
        self.store.begin_amendment("fix", **request)
        self.store.set_state("paused")
        self.store.apply_amendment("fix")
        self.store.finish_amendment("fix")
        self.assertEqual(self.store.project()["state"], "paused")

    def test_cancel_before_publication_can_abort_without_view_change(self):
        request = self.prepare()
        self.store.begin_amendment("fix", **request)
        self.store.set_state("cancelling")
        self.store.abort_amendment("fix")
        self.store.require_ready()
        self.assertEqual(self.store.amendment("fix")["state"], "aborted")
        self.assertEqual(
            self.store.items()[0]["plan"], request["expected_item"]["plan"]
        )

    def test_cancel_after_remote_apply_completes_without_dispatch(self):
        request = self.prepare()
        self.store.begin_amendment("fix", **request)
        self.store.set_state("cancelling")
        self.store.finish_item("a", "cancelled", "owned cancellation completed")
        self.store.apply_amendment("fix")
        self.store.finish_amendment("fix")
        self.assertEqual(self.store.project()["state"], "cancelling")
        self.assertEqual(self.store.items()[0]["state"], "cancelled")

    def test_scope_change_cannot_change_limits_or_checks(self):
        request = self.prepare()
        for key, value in (("max_attempts", 10), ("checks", [["true"]])):
            changed = copy.deepcopy(request)
            changed["replacement_plan"]["tasks"][0][key] = value
            changed["replacement_spec"]["plan"] = changed["replacement_plan"]
            with self.assertRaises(ProjectStoreError):
                self.store.begin_amendment("fix", **changed)
        self.assertEqual(self.store.pending_amendments(), [])

    def test_stale_and_different_replay_are_rejected(self):
        request = self.prepare()
        stale = copy.deepcopy(request)
        stale["expected_item"]["planning_attempts"] += 1
        with self.assertRaisesRegex(ProjectStoreError, "stale"):
            self.store.begin_amendment("fix", **stale)
        self.store.begin_amendment("fix", **request)
        request["reason"] = "different request"
        with self.assertRaisesRegex(ProjectStoreError, "different"):
            self.store.begin_amendment("fix", **request)


if __name__ == "__main__":
    unittest.main()
