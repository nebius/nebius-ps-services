"""Real batch admission/delivery with deterministic concurrent native seams.

All state and the cross-host native pool are isolated by ProjectTests.setUp.
No installed controller, native CLI, or user workspace is involved.
"""

import json
import threading
import unittest
from unittest.mock import patch

from local_workflow import project, runner
import test_local_workflow_project as fixtures


class ParallelProjectTests(unittest.TestCase):
    setUp = fixtures.ProjectTests.setUp
    plan = fixtures.ProjectTests.plan
    backlog = fixtures.ProjectTests.backlog
    admit = fixtures.ProjectTests.admit
    native = fixtures.ProjectTests.native
    controller = fixtures.ProjectTests.controller

    def independent(self, counts=(1, 1)):
        backlog = self.backlog()
        for item, count in zip(backlog["items"], counts, strict=True):
            item["dependencies"] = []
            item["plan"]["tasks"] = [
                self.plan(item["id"] + str(index))["tasks"][0] for index in range(count)
            ]
            item["write_paths"] = [
                path for task in item["plan"]["tasks"] for path in task["write_paths"]
            ]
        return backlog

    @staticmethod
    def task(prompt):
        return json.loads(
            prompt.split("\n", 1)[1].split("\n\nEngineering procedure", 1)[0]
        )["task"]

    def owner(self, backlog, native, maximum=2):
        admission = self.admit(backlog, max_workers=maximum)

        def controller(directory, **kwargs):
            return runner.Controller(
                directory,
                native=native,
                command=lambda *args, **kw: {
                    "status": "succeeded",
                    "quiescent": True,
                    "exitcode": 0,
                },
                observe_resources=lambda: {"admit": True},
                **kwargs,
            )

        return project.Project(
            admission["project_dir"],
            controller=controller,
            observe_resources=lambda: {"admit": True},
            wait_seconds=0.01,
        )

    def test_independent_batches_overlap_without_competing_execute_loops(self):
        barrier = threading.Barrier(2)
        observed = []

        def native(*args, **kwargs):
            if not kwargs.get("readonly"):
                observed.append(self.task(args[2])["id"])
                barrier.wait(timeout=10)
            return self.native(*args, **kwargs)

        owner = self.owner(self.independent(), native)
        with patch.object(
            runner.Controller,
            "execute",
            side_effect=AssertionError("competing greedy loop"),
        ):
            result = owner.execute()
        self.assertEqual(result["state"], "completed", result)
        self.assertCountEqual(observed, ["task-one0", "task-two0"])
        self.assertEqual(result["managed_native_slots"], 0)

    def test_three_batches_share_eight_slots_and_one_reservation_per_round(self):
        backlog = self.independent((3, 3))
        third = project.from_plan(self.plan("three"))["items"][0]
        third["id"] = "three"
        third["plan"]["tasks"] = [
            self.plan("three" + str(index))["tasks"][0] for index in range(3)
        ]
        third["write_paths"] = [
            task["write_paths"][0] for task in third["plan"]["tasks"]
        ]
        backlog["items"].append(third)
        barrier, lock = threading.Barrier(8), threading.Lock()
        entered, peak, active, reservations = [], 0, 0, []

        def native(*args, **kwargs):
            nonlocal peak, active
            if kwargs.get("readonly"):
                return self.native(*args, **kwargs)
            with lock:
                entered.append(self.task(args[2])["id"])
                first_round = len(entered) <= 8
                active += 1
                peak = max(peak, active)
            try:
                self.assertLessEqual(len(owner._planning_capacity().active()), 8)
                if first_round:
                    barrier.wait(timeout=20)
                return self.native(*args, **kwargs)
            finally:
                with lock:
                    active -= 1

        owner = self.owner(backlog, native, maximum=8)
        original = runner.Controller.submit_one

        def submit(control, pool):
            result = original(control, pool)
            if result is not None:
                reservations.append(result[1]["id"])
            return result

        with patch.object(runner.Controller, "submit_one", new=submit):
            result = owner.execute()
        self.assertEqual(result["state"], "completed", result)
        self.assertEqual(peak, 8)
        self.assertEqual(
            reservations[:6],
            [
                "task-one0",
                "task-two0",
                "task-three0",
                "task-one1",
                "task-two1",
                "task-three1",
            ],
        )
        self.assertEqual(len(entered), 9)

    def test_one_slot_rotates_batches_and_preserves_cursor_after_restart(self):
        order = []

        def native(*args, **kwargs):
            if not kwargs.get("readonly"):
                order.append(self.task(args[2])["id"])
            return self.native(*args, **kwargs)

        owner = self.owner(self.independent((3, 1)), native, maximum=1)
        owner.store.advance_cursor("one")
        owner = project.Project(
            owner.directory,
            controller=owner.controller,
            observe_resources=lambda: {"admit": True},
            wait_seconds=0.01,
        )
        result = owner.execute()
        self.assertEqual(result["state"], "completed", result)
        self.assertEqual(order[:2], ["task-two0", "task-one0"])
        self.assertEqual(len(order), 4)
        for item in owner.store.items():
            control = self.controller(item["run_dir"])
            self.assertTrue(
                all(
                    task["attempt"] == 1
                    for task in control.store.list_tasks(control.id)
                )
            )

    def test_short_batch_refills_while_unrelated_task_is_still_running(self):
        long_started, refill_started = threading.Event(), threading.Event()
        order = []

        def native(*args, **kwargs):
            if not kwargs.get("readonly"):
                task = self.task(args[2])["id"]
                order.append(task)
                if task == "task-one0":
                    long_started.set()
                    if not refill_started.wait(10):
                        raise AssertionError("short batch waited for unrelated task")
                elif task == "task-two0":
                    if not long_started.wait(10):
                        raise AssertionError("first round did not admit both batches")
                elif task == "task-two1":
                    refill_started.set()
            return self.native(*args, **kwargs)

        owner = self.owner(self.independent((1, 2)), native)
        result = owner.execute()
        self.assertEqual(result["state"], "completed", result)
        self.assertTrue(refill_started.is_set())
        self.assertEqual(set(order[:2]), {"task-one0", "task-two0"})

    def test_aggregate_claims_are_held_through_delivery(self):
        backlog = self.independent()
        # Accepted batches overlap, despite their task-level paths being disjoint.
        backlog["items"][0]["write_paths"].append("two0.txt")
        observations = []

        def native(*args, **kwargs):
            if not kwargs.get("readonly"):
                task = self.task(args[2])["id"]
                observations.append((task, (self.source / "one0.txt").exists()))
            return self.native(*args, **kwargs)

        result = self.owner(backlog, native).execute()
        self.assertEqual(result["state"], "completed", result)
        self.assertEqual(observations, [("task-one0", False), ("task-two0", True)])

    def test_declared_exclusive_resource_serializes_disjoint_batches(self):
        backlog = self.independent()
        for item in backlog["items"]:
            item["exclusive_resources"] = ["shared-test-service"]
        observations = []

        def native(*args, **kwargs):
            if not kwargs.get("readonly"):
                observations.append(
                    (self.task(args[2])["id"], (self.source / "one0.txt").exists())
                )
            return self.native(*args, **kwargs)

        result = self.owner(backlog, native).execute()
        self.assertEqual(result["state"], "completed", result)
        self.assertEqual(observations, [("task-one0", False), ("task-two0", True)])

    def test_intake_failure_does_not_stall_unrelated_batch(self):
        owner = self.owner(self.independent(), self.native)
        original = runner.start

        def start(root, host, profile, plan, **kwargs):
            if plan["objective"] == "Deliver one":
                raise runner.RunnerError("exact first intake failed")
            return original(root, host, profile, plan, **kwargs)

        with patch.object(runner, "start", side_effect=start):
            result = owner.execute()
        self.assertEqual(result["state"], "blocked", result)
        self.assertEqual(result["counts"]["delivered"], 1)
        self.assertEqual(owner.store.items()[0]["reason"], "exact first intake failed")

    def test_batch_release_mismatch_prevents_ownership_without_spending(self):
        owner = self.owner(self.independent(), self.native)
        original = owner._run_release_matches

        def matches(item):
            return item["id"] != "one" and original(item)

        with patch.object(owner, "_run_release_matches", side_effect=matches):
            result = owner.execute()
        self.assertEqual(result["state"], "blocked", result)
        first, second = owner.store.items()
        self.assertEqual(first["reason"], "batch_runtime_amendment_required")
        self.assertEqual(second["state"], "delivered")
        control = self.controller(first["run_dir"])
        self.assertEqual(control.store.list_tasks(control.id)[0]["attempt"], 0)

    def test_pause_drains_owned_work_and_never_admits_a_later_batch(self):
        backlog = self.independent()
        entered = threading.Event()
        calls = []

        def native(*args, **kwargs):
            if not kwargs.get("readonly"):
                calls.append(self.task(args[2])["id"])
                owner.store.set_state("paused")
                entered.set()
            return self.native(*args, **kwargs)

        owner = self.owner(backlog, native, maximum=1)
        result = owner.execute()
        self.assertTrue(entered.is_set())
        self.assertEqual(result["state"], "paused", result)
        self.assertEqual(calls, ["task-one0"])
        self.assertIsNone(owner.store.items()[1]["run_dir"])
        self.assertEqual(owner._planning_capacity().active(), [])

    def test_pause_during_intake_binding_is_not_overwritten_by_error_handler(self):
        owner = self.owner(self.independent(), self.native)
        original = owner.store.bind_run

        def pause(identifier, run_dir):
            owner.store.set_state("paused")
            return original(identifier, run_dir)

        with patch.object(owner.store, "bind_run", side_effect=pause):
            result = owner.execute()
        self.assertEqual(result["state"], "paused", result)
        self.assertEqual(result["active_claims"], 0)

    def test_cancel_during_intake_binding_remains_cancelled(self):
        owner = self.owner(self.independent(), self.native)
        original = owner.store.bind_run

        def cancel(identifier, run_dir):
            owner.store.set_state("cancelling")
            return original(identifier, run_dir)

        with patch.object(owner.store, "bind_run", side_effect=cancel):
            result = owner.execute()
        self.assertEqual(result["state"], "cancelled", result)
        self.assertEqual(result["active_claims"], 0)

    def test_parent_directory_scope_conflicts_with_nested_scope(self):
        backlog = self.independent()
        first, second = backlog["items"]
        first["write_paths"] = ["docs"]
        first["plan"]["tasks"][0]["write_paths"] = ["docs/guide.md"]
        second["write_paths"] = ["docs/nested/**"]
        second["plan"]["tasks"][0]["write_paths"] = ["docs/nested/notes.md"]
        owner = self.owner(backlog, self.native)
        items = owner.store.items()
        items[0]["state"] = "planning"
        items[0]["planning_attempts"] = 1
        self.assertFalse(owner._independent(items[1], items))

    def test_invalid_exclusive_resource_contract_is_refused_before_admission(self):
        for resources in ("shared", ["shared", "shared"], [""], [None]):
            backlog = self.independent()
            backlog["items"][0]["exclusive_resources"] = resources
            with (
                self.subTest(resources=resources),
                self.assertRaisesRegex(runner.RunnerError, "Exclusive resources"),
            ):
                self.admit(backlog)
        self.assertFalse(self.state.exists())

    def test_continue_retains_exhausted_attempt_and_independent_delivery(self):
        calls = []

        def native(*args, **kwargs):
            if not kwargs.get("readonly") and self.task(args[2])["id"] == "task-one0":
                calls.append("one")
                return {
                    "status": "blocked",
                    "quiescent": True,
                    "reason": "requires_attention",
                }
            return self.native(*args, **kwargs)

        owner = self.owner(self.independent(), native)
        first = owner.execute()
        self.assertEqual(first["counts"]["delivered"], 1, first)
        bound = [item["run_dir"] for item in owner.store.items()]
        owner.control("continue")
        result = owner.execute()
        self.assertEqual(result["counts"]["delivered"], 1, result)
        self.assertEqual(calls, ["one"])
        self.assertEqual(bound, [item["run_dir"] for item in owner.store.items()])
        control = self.controller(bound[0])
        self.assertEqual(control.store.list_tasks(control.id)[0]["attempt"], 1)


if __name__ == "__main__":
    unittest.main()
