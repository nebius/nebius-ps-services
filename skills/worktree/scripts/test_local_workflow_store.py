"""Disposable-state checks for scheduling and publication boundaries."""

from __future__ import annotations

import concurrent.futures
import contextlib
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from local_workflow.store import (
    Store,
    StoreError,
    StaleResultError,
    paths_conflict,
    validate_plan,
)


def task(task_id, *, paths=(), depends=(), attempts=3):
    return {
        "id": task_id,
        "goal": "Change " + task_id,
        "write_paths": list(paths),
        "depends_on": list(depends),
        "max_attempts": attempts,
        "timeout_seconds": 30,
        "checks": [["python3", "-c", "pass"]],
    }


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="local-workflow-store-")
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "state.sqlite3"
        self.store = Store(self.path)

    def create(
        self, tasks=None, *, run_id="run", metadata=None, project_root="/project"
    ):
        return self.store.create_run(
            run_id,
            "implement",
            project_root,
            "Objective",
            {"tasks": tasks or [task("a")]},
            metadata or {},
        )

    def launch(self, value):
        return self.store.record_launch(
            value["run_id"],
            value["id"],
            value["attempt"],
            {"native_id": value["reservation_nonce"]},
            reservation_nonce=value["reservation_nonce"],
            owner_generation=value["owner_generation"],
        )

    def finish(self, value, status="succeeded", result=None):
        return self.store.complete_task(
            value["run_id"],
            value["id"],
            value["attempt"],
            status,
            result or {"verified_commit": "abc"},
            reservation_nonce=value["reservation_nonce"],
            owner_generation=value["owner_generation"],
        )

    def test_independent_tasks_overlap_and_dependency_refills_without_wave_barrier(
        self,
    ):
        self.create(
            [
                task("a", paths=["backend/**"]),
                task("b", paths=["frontend/**"]),
                task("c", paths=["backend/a.py"], depends=["a"]),
            ]
        )
        a, b = self.store.reserve_ready("run", 8)
        self.launch(a)
        self.launch(b)
        self.finish(a)
        (c,) = self.store.reserve_ready("run", 8)
        self.assertEqual(c["id"], "c")
        self.assertEqual(self.store.get_task("run", "b")["status"], "running")
        self.assertEqual(self.store.status("run")["active_tasks"], 2)

    def test_exact_and_component_prefix_claims_with_cross_run_exclusion(self):
        self.create(
            [
                task("a", paths=["src/**"]),
                task("b", paths=["src/a.py"]),
                task("c", paths=["src-other/a.py"]),
            ]
        )
        self.assertEqual(
            [v["id"] for v in self.store.reserve_ready("run", 8)], ["a", "c"]
        )
        self.create([task("d", paths=["src/sub/a.py"])], run_id="other")
        self.assertEqual(self.store.reserve_ready("other", 8), [])
        self.create(
            [task("nested", paths=["a.py"])],
            run_id="nested",
            project_root="/project/src",
        )
        self.assertEqual(self.store.reserve_ready("nested", 8), [])
        self.create(
            [task("e", paths=["src/sub/a.py"])],
            run_id="different",
            project_root="/elsewhere",
        )
        self.assertEqual(len(self.store.reserve_ready("different", 8)), 1)
        for left, right in [("a", "a"), ("a/**", "a"), ("a/**", "a/b/**")]:
            self.assertTrue(paths_conflict(left, right))
            self.assertTrue(paths_conflict(right, left))
        self.assertFalse(paths_conflict("a/**", "ab/file"))

    def test_racing_reservations_never_duplicate_or_overbook(self):
        self.create(
            [task(f"t{i}", paths=[f"p{i}"]) for i in range(20)],
            metadata={"max_workers": 4},
        )
        barrier = threading.Barrier(12)

        def reserve(_):
            barrier.wait()
            return self.store.reserve_ready("run", 4)

        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            rows = [row for batch in pool.map(reserve, range(12)) for row in batch]
        self.assertEqual(len(rows), 4)
        self.assertEqual(len({row["reservation_nonce"] for row in rows}), 4)
        self.assertEqual(len({row["id"] for row in rows}), 4)
        self.assertEqual(self.store.status("run")["active_tasks"], 4)

    def test_global_eight_task_ceiling_and_conflicting_claim_race(self):
        self.create([task(f"a{i}") for i in range(8)])
        self.create([task(f"b{i}") for i in range(8)], run_id="other")
        self.assertEqual(len(self.store.reserve_ready("run", 8)), 8)
        self.assertEqual(self.store.reserve_ready("other", 8), [])

    def planning_slot(self, reservation="plan", *, stage="planning"):
        return self.store.reserve_native_slot(
            reservation,
            project_id="planning-project",
            owner={
                "project_dir": "/planning",
                "item_id": "item",
                "planning_attempt": 1,
                "artifacts": "/planning/item/1",
            },
            stage=stage,
        )

    def release_slot(self, slot, observation=None):
        return self.store.finish_native_slot(
            slot["reservation_id"],
            owner=slot["owner"],
            stage=slot["stage"],
            observation=observation
            if observation is not None
            else {"quiescent": True, "reason": "owned invocations reaped"},
        )

    def test_eight_tasks_block_planning_without_reservation_or_attempt_effect(self):
        self.create([task(f"a{i}") for i in range(8)])
        self.assertEqual(len(self.store.reserve_ready("run", 8)), 8)
        before = self.store.list_tasks("run")
        self.assertIsNone(self.planning_slot())
        self.assertEqual(self.store.native_slots(), [])
        self.assertEqual(self.store.list_tasks("run"), before)

    def test_seven_tasks_and_planning_block_other_project_task_then_release(self):
        self.create([task(f"a{i}") for i in range(7)])
        self.store.reserve_ready("run", 8)
        slot = self.planning_slot()
        self.create(run_id="other", project_root="/other")
        self.assertEqual(self.store.reserve_ready("other", 1), [])
        self.assertEqual(
            self.store.scheduling_assessment("other"),
            {"status": "wait", "reason": "shared_capacity"},
        )
        self.assertEqual(self.store.get_task("other", "a")["attempt"], 0)
        self.assertEqual(self.release_slot(slot)["state"], "released")
        self.assertEqual(self.store.scheduling_assessment("other")["status"], "ready")
        self.assertEqual(self.store.reserve_ready("other", 1)[0]["attempt"], 1)

    def test_unknown_planning_retains_slot_through_reopen_and_exact_replay(self):
        self.create([task(f"a{i}") for i in range(7)])
        self.store.reserve_ready("run", 8)
        slot = self.planning_slot()
        for observation in (
            {"quiescent": False, "reason": "child still exists"},
            {"quiescent": None, "reason": "identity unreadable"},
            {"reason": "supervisor interrupted"},
        ):
            retained = self.release_slot(slot, observation)
            self.assertEqual(retained["state"], "unknown")
            self.store = Store(self.path, create=False)
            self.assertEqual(self.planning_slot(), retained)
            self.assertIsNone(self.planning_slot("other-plan"))
            self.assertEqual(self.store.native_slots(active_only=True), [retained])
        with self.store._connection() as connection:
            states = [
                row[0]
                for row in connection.execute(
                    "SELECT state FROM native_slot_events ORDER BY seq"
                )
            ]
        self.assertEqual(states, ["reserved", "unknown", "unknown", "unknown"])
        self.assertEqual(self.release_slot(slot)["state"], "released")
        self.assertIsNotNone(self.planning_slot("other-plan"))

    def test_native_slot_identity_and_terminal_record_cannot_be_replaced(self):
        slot = self.planning_slot()
        self.assertEqual(self.planning_slot(), slot)
        for changes in (
            {"project_id": "other-project"},
            {"owner": {**slot["owner"], "planning_attempt": 2}},
            {"stage": "reviewer"},
        ):
            arguments = {
                "project_id": slot["project_id"],
                "owner": slot["owner"],
                "stage": slot["stage"],
                **changes,
            }
            with self.subTest(changes=changes), self.assertRaises(StaleResultError):
                self.store.reserve_native_slot("plan", **arguments)
        for changes in (
            {"owner": {**slot["owner"], "planning_attempt": 2}},
            {"stage": "reviewer"},
        ):
            arguments = {"owner": slot["owner"], "stage": slot["stage"], **changes}
            with self.subTest(changes=changes), self.assertRaises(StaleResultError):
                self.store.finish_native_slot(
                    "plan", **arguments, observation={"quiescent": True}
                )
        for invalid in (1, "true", [], {}):
            with self.subTest(invalid=invalid), self.assertRaises(StoreError):
                self.release_slot(slot, {"quiescent": invalid})
        self.assertEqual(self.store.native_slots(active_only=True), [slot])
        released = self.release_slot(slot)
        self.assertEqual(self.release_slot(slot), released)
        self.assertEqual(self.planning_slot(), released)
        self.assertEqual(self.store.native_slots(active_only=True), [])
        with self.assertRaises(StaleResultError):
            self.release_slot(slot, {"quiescent": False})
        with self.store._connection() as connection:
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM native_slot_events"
                ).fetchone()[0],
                2,
            )

    def test_racing_planning_and_task_admission_share_the_last_slot(self):
        self.create([task(f"a{i}") for i in range(8)])
        self.store.reserve_ready("run", 7)
        barrier = threading.Barrier(2)

        def reserve_task():
            barrier.wait()
            return self.store.reserve_ready("run", 1)

        def reserve_plan():
            barrier.wait()
            return self.planning_slot()

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            task_future, plan_future = (
                pool.submit(reserve_task),
                pool.submit(reserve_plan),
            )
            tasks, plan = task_future.result(), plan_future.result()
        self.assertEqual(len(tasks) + (plan is not None), 1)
        self.assertEqual(
            self.store.status("run")["active_tasks"]
            + len(self.store.native_slots(active_only=True)),
            8,
        )

    def test_planners_across_projects_share_limit_and_reviewer_uses_same_capacity(self):
        for number in range(8):
            self.assertIsNotNone(
                self.store.reserve_native_slot(
                    f"p{number}",
                    project_id=f"project{number}",
                    owner={"invocation": f"owned-{number}"},
                    stage="planner" if number % 2 else "reviewer",
                )
            )
        self.assertIsNone(self.planning_slot())
        self.assertEqual(len(self.store.native_slots(project_id="project3")), 1)
        self.create()
        self.assertEqual(self.store.reserve_ready("run", 1), [])

    def test_additive_slot_initialization_preserves_v2_and_requires_explicit_write(
        self,
    ):
        self.create()
        before = (
            self.store.get_run("run"),
            self.store.list_tasks("run"),
            self.store.events("run"),
        )
        # Missing slot table fixture: create=False can still inspect its records,
        # but a new engine cannot silently admit native work without slot state.
        with self.store._connection() as connection:
            connection.execute("DROP TABLE native_slot_events")
            connection.execute("DROP TABLE native_slots")
        readonly = Store(self.path, create=False)
        self.assertEqual(readonly.get_run("run"), before[0])
        with self.assertRaisesRegex(StoreError, "require initialization"):
            readonly.reserve_ready("run", 1)
        self.store = Store(self.path)
        self.assertEqual(
            (
                self.store.get_run("run"),
                self.store.list_tasks("run"),
                self.store.events("run"),
            ),
            before,
        )
        with self.store._connection() as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 2)
        self.assertIsNotNone(self.planning_slot())

    def test_same_project_siblings_keep_full_scope_through_blocked_delivery(self):
        self.create([task("a", paths=["one.txt"])], metadata={"project_id": "project"})
        reserved = self.store.reserve_ready("run", 1)[0]
        self.launch(reserved)
        self.assertEqual(
            len(
                self.store.sibling_admission(
                    "project", "/project", {"tasks": [task("b", paths=["two.txt"])]}
                )
            ),
            1,
        )
        with self.assertRaisesRegex(StoreError, "overlaps"):
            self.store.sibling_admission(
                "project", "/project", {"tasks": [task("b", paths=["one.txt"])]}
            )
        self.finish(reserved, status="blocked")
        self.store.set_run_state("run", "blocked")
        with self.assertRaisesRegex(StoreError, "overlaps"):
            self.store.sibling_admission(
                "project", "/project", {"tasks": [task("b", paths=["one.txt"])]}
            )
        with self.assertRaisesRegex(StoreError, "another project"):
            self.store.sibling_admission(
                "foreign", "/project", {"tasks": [task("b", paths=["two.txt"])]}
            )
        with self.assertRaisesRegex(StoreError, "blocked predecessor"):
            self.store.set_run_state("run", "active")
            self.store.independent_admission(
                "run", {"tasks": [task("b", paths=["two.txt"])]}
            )

    def test_ready_assessment_and_capacity_cas_preserve_attempts(self):
        self.create([task("a", paths=["one.txt"]), task("b", paths=["two.txt"])])
        first = self.store.ready_task("run")
        self.assertEqual((first["id"], first["attempt"]), ("a", 0))
        wrong = {
            "lease_id": "lease",
            "owner": {"run_id": "run", "task_id": "a", "attempt": 2},
        }
        with self.assertRaisesRegex(StaleResultError, "capacity lease"):
            self.store.reserve_ready("run", 1, task_id="a", capacity_lease=wrong)
        self.assertEqual(self.store.get_task("run", "a")["attempt"], 0)
        lease = {
            "lease_id": "lease",
            "owner": {"run_id": "run", "task_id": "a", "attempt": 1, "role": "task"},
        }
        first = self.store.reserve_ready("run", 1, task_id="a", capacity_lease=lease)[0]
        self.assertEqual(first["capacity_lease"], lease)
        self.assertEqual(self.store.get_task("run", "a")["capacity_lease"], lease)
        self.assertEqual(self.store.ready_task("run")["id"], "b")
        self.assertEqual(
            self.store.reserve_ready("run", 1, task_id="a", capacity_lease=lease), []
        )

    def test_exclusive_resources_block_tasks_and_sibling_batches(self):
        plan = {
            "tasks": [
                {**task("a", paths=["one"]), "exclusive_resources": ["fixture"]},
                {**task("b", paths=["two"]), "exclusive_resources": ["fixture"]},
            ]
        }
        self.store.create_run(
            "run", "implement", "/project", "Objective", plan, {"project_id": "project"}
        )
        self.assertEqual(
            [row["id"] for row in self.store.reserve_ready("run", 8)], ["a"]
        )
        self.assertIsNone(self.store.ready_task("run"))
        with self.assertRaisesRegex(StoreError, "resource conflict"):
            self.store.sibling_admission(
                "project",
                "/project",
                {
                    "tasks": [task("c", paths=["three"])],
                    "exclusive_resources": ["fixture"],
                },
            )
        for resources in (["same", "same"], [""], [1], "name"):
            with self.assertRaisesRegex(StoreError, "exclusive_resources"):
                validate_plan({"tasks": [task("t")], "exclusive_resources": resources})

    def test_opening_database_retains_uncertain_reserved_and_running_writers(self):
        self.create([task("a", paths=["same"]), task("b", paths=["same"]), task("c")])
        a, c = self.store.reserve_ready("run", 8)
        self.launch(c)
        before = self.store.list_tasks("run")
        reopened = Store(self.path)
        self.assertEqual(reopened.list_tasks("run"), before)
        self.assertEqual(reopened.reserve_ready("run", 8), [])
        self.assertEqual(reopened.get_task("run", a["id"])["status"], "reserved")
        self.assertEqual(reopened.get_task("run", c["id"])["status"], "running")

    def test_exact_duplicate_launch_and_completion_publish_once(self):
        self.create()
        (a,) = self.store.reserve_ready("run", 1)
        self.launch(a)
        self.launch(a)
        with self.assertRaises(StoreError):
            self.store.record_launch("run", "a", 1, {"native_id": "different"})
        first = self.finish(a)
        self.assertEqual(self.finish(a), first)
        with self.assertRaises(StaleResultError):
            self.finish(a, result={"verified_commit": "different"})
        kinds = [e["kind"] for e in self.store.events("run")]
        self.assertEqual(kinds.count("task_launched"), 1)
        self.assertEqual(kinds.count("task_completed"), 1)

    def test_duplicate_completion_race_is_idempotent(self):
        self.create()
        (a,) = self.store.reserve_ready("run", 1)
        self.launch(a)
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.finish(a), range(8)))
        self.assertTrue(all(result == results[0] for result in results))
        self.assertEqual(
            sum(
                event["kind"] == "task_completed" for event in self.store.events("run")
            ),
            1,
        )

    def test_budget_is_cumulative_and_old_results_are_rejected(self):
        self.create([task("a", attempts=2)])
        (first,) = self.store.reserve_ready("run", 1)
        self.launch(first)
        self.finish(first, "blocked", {"failure": "first"})
        self.store.retry_task("run", "a")
        (second,) = self.store.reserve_ready("run", 1)
        self.assertEqual(second["attempt"], 2)
        self.assertEqual(second["prior_attempt"], 1)
        self.assertEqual(second["prior_result"], {"failure": "first"})
        self.assertNotEqual(second["reservation_nonce"], first["reservation_nonce"])
        with self.assertRaises(StaleResultError):
            self.finish(first, "blocked", {"failure": "first"})
        with self.assertRaises(StaleResultError):
            self.store.record_launch(
                "run",
                "a",
                2,
                {"native_id": "bad"},
                reservation_nonce=first["reservation_nonce"],
            )
        self.launch(second)
        self.finish(second, "blocked", {"failure": "second"})
        with self.assertRaises(StoreError):
            self.store.retry_task("run", "a")
        self.assertEqual(Store(self.path).get_task("run", "a")["attempt"], 2)

    def test_owner_replacement_fences_old_results_without_releasing_claims(self):
        self.create([task("a", paths=["same"]), task("b", paths=["same"])])
        first = self.store.claim_owner("run", "controller1")
        (a,) = self.store.reserve_ready("run", 1)
        self.launch(a)
        owner = self.store.claim_owner(
            "run", "controller2", expected_generation=first["owner_generation"]
        )
        self.assertEqual(owner["owner_generation"], first["owner_generation"] + 1)
        with self.assertRaises(StaleResultError):
            self.finish(a)
        with self.assertRaises(StaleResultError):
            self.store.heartbeat("run", "a", 1)
        self.assertEqual(self.store.reserve_ready("run", 8), [])
        with self.assertRaises(StoreError):
            self.store.reconcile_task(
                "run",
                "a",
                1,
                "blocked",
                {},
                expected_generation=owner["owner_generation"],
            )
        self.store.reconcile_task(
            "run",
            "a",
            1,
            "blocked",
            {"reconciliation": "observed stopped; no integration"},
            expected_generation=owner["owner_generation"],
        )
        self.assertEqual(self.store.reserve_ready("run", 8)[0]["id"], "b")

    def test_imported_budgets_preserve_consumption_without_fictitious_attempts(self):
        metadata = {
            "import_attempts": {"a": 2, "b": 3},
            "import_budget_evidence": {
                "a": {"original_record": "retained/a.json"},
                "b": "retained/b.json",
            },
        }
        self.create([task("a", attempts=3), task("b", attempts=3)], metadata=metadata)
        self.assertEqual(self.store.get_run("run")["metadata"], metadata)
        self.assertEqual(self.store.get_task("run", "b")["status"], "blocked")
        with self.assertRaises(StoreError):
            self.store.retry_task("run", "b")
        (a,) = self.store.reserve_ready("run", 1)
        self.assertEqual(a["attempt"], 3)
        self.assertIsNone(a["prior_attempt"])
        self.assertIsNone(a["prior_result"])
        with self.store._connection() as connection:
            rows = connection.execute("SELECT task_id,attempt FROM attempts").fetchall()
        self.assertEqual([tuple(row) for row in rows], [("a", 3)])
        self.launch(a)
        self.finish(a, "blocked", {"failure": "still fails"})
        with self.assertRaises(StoreError):
            self.store.retry_task("run", "a")

    def test_import_budget_validation(self):
        for metadata in (
            {"import_attempts": {"missing": 1}},
            {"import_attempts": {"a": -1}},
            {"import_attempts": {"a": True}},
            {"import_attempts": {"a": 4}, "import_budget_evidence": {"a": "record"}},
            {"import_attempts": {"a": 1}},
            {"import_attempts": {"a": 1}, "import_budget_evidence": {"a": {}}},
        ):
            with self.subTest(metadata=metadata), self.assertRaises(StoreError):
                self.create(metadata=metadata)

    def test_cancellation_retains_claims_until_exact_terminal_reconciliation(self):
        self.create([task("a", paths=["same"]), task("b", depends=["a"])])
        (a,) = self.store.reserve_ready("run", 1)
        self.launch(a)
        cancelled = self.store.cancel_run("run")
        self.assertEqual(cancelled["state"], "cancelling")
        self.assertEqual(self.store.cancel_run("run"), cancelled)
        self.assertEqual(self.store.get_task("run", "b")["status"], "cancelled")
        self.create([task("c", paths=["same"])], run_id="other")
        self.assertEqual(self.store.reserve_ready("other", 1), [])
        with self.assertRaises(StaleResultError):
            self.finish(a)
        self.finish(a, "cancelled", {"descendants_stopped": True})
        self.assertEqual(self.store.get_run("run")["state"], "cancelled")
        self.assertEqual(len(self.store.reserve_ready("other", 1)), 1)
        with self.assertRaises(StoreError):
            self.store.set_run_state("run", "active")

    def test_pending_external_operation_is_not_replayed_or_implicitly_completed(self):
        self.create()
        self.store.claim_owner("run", "one")
        original = self.store.begin_operation(
            "run", "delivery1", "delivery", {"tree": "abc"}
        )
        self.assertEqual(
            Store(self.path).begin_operation(
                "run", "delivery1", "delivery", {"tree": "abc"}
            ),
            original,
        )
        self.assertEqual(original["state"], "pending")
        with self.assertRaises(StoreError):
            self.store.begin_operation(
                "run", "delivery1", "delivery", {"tree": "other"}
            )

        owner = self.store.claim_owner("run", "two", expected_generation=1)
        with self.assertRaises(StaleResultError):
            self.store.finish_operation("run", "delivery1", {"delivered": "abc"})
        final = {"delivered": "abc", "reconciliation": "exact destination observed"}
        result = self.store.finish_operation(
            "run", "delivery1", final, expected_generation=owner["owner_generation"]
        )
        self.assertEqual(self.store.finish_operation("run", "delivery1", final), result)
        self.assertEqual(self.store.operations("run", pending_only=True), [])

    def test_cancellation_waits_for_delivery_reconciliation(self):
        self.create()
        self.store.begin_operation(
            "run", "delivery", "delivery", {"candidate": "checked"}
        )
        cancelled = self.store.cancel_run("run")
        self.assertEqual(cancelled["state"], "cancelling")
        self.store.finish_operation(
            "run",
            "delivery",
            {"status": "cancelled", "reconciliation": True},
            expected_generation=cancelled["owner_generation"],
        )
        self.assertEqual(self.store.get_run("run")["state"], "cancelled")

    def test_controller_cas_fences_stale_scheduling_and_state_changes(self):
        self.create()
        self.store.claim_owner("run", "one")
        owner = self.store.claim_owner("run", "two", expected_generation=1)
        self.assertEqual(
            self.store.claim_owner("run", "two", expected_generation=1), owner
        )
        actions = [
            lambda: self.store.reserve_ready("run", 1, expected_generation=1),
            lambda: self.store.set_run_state("run", "paused", expected_generation=1),
            lambda: self.store.cancel_run("run", expected_generation=1),
            lambda: self.store.begin_operation(
                "run", "op", "delivery", {}, expected_generation=1
            ),
            lambda: self.store.retry_task("run", "a", expected_generation=1),
        ]
        for action in actions:
            with self.assertRaises(StaleResultError):
                action()
        self.assertEqual(self.store.get_task("run", "a")["status"], "pending")

    def test_completion_waits_for_external_operation_reconciliation(self):
        self.create()
        (a,) = self.store.reserve_ready("run", 1)
        self.launch(a)
        self.finish(a)
        self.store.begin_operation("run", "delivery", "delivery", {"tree": "abc"})
        with self.assertRaises(StoreError):
            self.store.set_run_state("run", "completed")
        self.store.finish_operation("run", "delivery", {"observed_destination": "abc"})
        self.assertEqual(
            self.store.set_run_state("run", "completed")["state"], "completed"
        )

    def test_failed_publication_rolls_back_reservation_and_claims(self):
        self.create()
        original_event = self.store._event

        def cut(*_args, **_kwargs):
            raise RuntimeError("publication interrupted")

        self.store._event = cut
        with self.assertRaises(RuntimeError):
            self.store.reserve_ready("run", 1)
        self.store._event = original_event
        (a,) = self.store.reserve_ready("run", 1)
        self.assertEqual(a["attempt"], 1)
        self.assertEqual(
            len([e for e in self.store.events("run") if e["kind"] == "task_reserved"]),
            1,
        )

    def test_run_idempotency_and_state_guards(self):
        original = self.create()
        self.assertEqual(self.create(), original)
        with self.assertRaises(StoreError):
            self.create([task("different")])
        self.store.set_run_state("run", "paused")
        self.assertEqual(self.store.reserve_ready("run", 1), [])
        self.store.set_run_state("run", "active")
        with self.assertRaises(StoreError):
            self.store.set_run_state("run", "completed")
        (a,) = self.store.reserve_ready("run", 1)
        with self.assertRaises(StoreError):
            self.finish(a)
        self.launch(a)
        self.finish(a)
        self.store.set_run_state("run", "completed")
        with self.assertRaises(StoreError):
            self.store.set_run_state("run", "active")

    def test_validation_rejects_cycles_duplicates_paths_and_nonfinite_data(self):
        invalid_plans = [
            {"tasks": []},
            {"tasks": [task("a"), task("a")]},
            {"tasks": [task("a", depends=["missing"])]},
            {"tasks": [task("a", depends=["b"]), task("b", depends=["a"])]},
            {"tasks": [task("a", depends=["a"])]},
            {"tasks": [dict(task("a"), depends_on="b")]},
            {"tasks": [dict(task("a"), max_attempts=True)]},
            {"tasks": [dict(task("a"), timeout_seconds=float("nan"))]},
            {"tasks": [dict(task("a"), timeout_seconds=float("inf"))]},
            {"tasks": [dict(task("a"), timeout_seconds=-1)]},
            {"tasks": [dict(task("a"), timeout_seconds=10**400)]},
            {"tasks": [dict(task("a"), checks=["python3"])]},
        ]
        invalid_plans.extend(
            {"tasks": [task("a", paths=[path])]}
            for path in (
                "../escape",
                "/absolute",
                "a/../../b",
                "a//b",
                "./a",
                "a/",
                "a/**/b",
                ".git/config",
                "C:\\escape",
                "a\0b",
                "a\\b",
                "a/../b",
                "**",
                "a/*",
            )
        )
        for plan in invalid_plans:
            with self.subTest(plan=plan), self.assertRaises(StoreError):
                validate_plan(plan)
        with self.assertRaises(StoreError):
            self.create(metadata={"max_workers": 9})
        with self.assertRaises(StoreError):
            self.create(metadata={"invalid": float("nan")})
        self.assertEqual(self.store.path.stat().st_mode & 0o777, 0o600)

    def test_private_modes_foreign_keys_wal_and_symlink_refusal(self):
        self.create()
        with self.store._connection() as connection:
            self.assertEqual(connection.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(
                connection.execute("PRAGMA journal_mode").fetchone()[0], "wal"
            )
            self.assertEqual(
                connection.execute("PRAGMA busy_timeout").fetchone()[0], 5000
            )
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    "INSERT INTO dependencies VALUES('run','a','absent')"
                )
            for suffix in ("", "-wal", "-shm"):
                file = Path(str(self.path) + suffix)
                if file.exists():
                    self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        link = Path(self.temp.name) / "link.sqlite3"
        link.symlink_to(self.path)
        with self.assertRaises(StoreError):
            Store(link)
        os.chmod(self.path, 0o644)
        with self.assertRaises(StoreError):
            Store(self.path)

    def test_large_history_status_and_heartbeat_never_read_history(self):
        self.create()
        (a,) = self.store.reserve_ready("run", 1)
        self.launch(a)
        with self.store._connection() as connection:
            connection.execute("BEGIN")
            connection.executemany(
                "INSERT INTO events(run_id,kind,payload_json,created_at) VALUES('run','old',?,0)",
                [(json.dumps({"retained": "x" * 256}),)] * 20000,
            )
            connection.execute("COMMIT")
        original_connection = self.store._connection
        visited = []

        @contextlib.contextmanager
        def history_denied():
            with original_connection() as connection:

                def authorizer(action, name, _column, _db, _source):
                    if action == sqlite3.SQLITE_READ:
                        visited.append(name)
                        if name in {"events", "attempts", "operations"}:
                            return sqlite3.SQLITE_DENY
                    return sqlite3.SQLITE_OK

                connection.set_authorizer(authorizer)
                yield connection

        self.store._connection = history_denied
        started = time.monotonic()
        self.assertEqual(self.store.status("run")["counts"], {"running": 1})
        self.store.heartbeat("run", "a", 1, {"stage": "checking"})
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertNotIn("events", visited)
        self.store._connection = original_connection
        first = self.store.events("run", limit=3)
        next_events = self.store.events("run", after=first[-1]["seq"], limit=2)
        self.assertTrue(all(row["seq"] > first[-1]["seq"] for row in next_events))


if __name__ == "__main__":
    unittest.main()
