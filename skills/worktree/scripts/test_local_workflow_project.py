"""Project continuation uses the real finite-run owner and isolated delivery."""

from pathlib import Path
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from local_workflow import hosts, project, runner


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="local-project-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "README.md").write_text("original\n")
        self.state = self.root / "state"
        environment = patch.dict(
            os.environ, {"LOCAL_WORKFLOW_STATE_HOME": str(self.state)}
        )
        environment.start()
        self.addCleanup(environment.stop)

    def plan(self, suffix):
        return {
            "schema": "local-workflow/plan-v1",
            "profile": "implement",
            "objective": "Deliver " + suffix,
            "tasks": [
                {
                    "id": "task-" + suffix,
                    "goal": "Write " + suffix,
                    "write_paths": [suffix + ".txt"],
                    "checks": [],
                    "max_attempts": 1,
                    "timeout_seconds": 10,
                }
            ],
            "checks": [[sys.executable, "-c", "print('checked')"]],
        }

    def backlog(self):
        first = project.from_plan(self.plan("one"))["items"][0]
        second = project.from_plan(self.plan("two"))["items"][0]
        first["id"], second["id"] = "one", "two"
        second["dependencies"] = ["one"]
        return {
            "schema": "local-workflow/backlog-v1",
            "profile": "implement",
            "objective": "Deliver both accepted increments",
            "items": [first, second],
        }

    def admit(self, backlog=None, max_workers=8):
        with patch.object(runner, "home", return_value=self.root / "runs"):
            return project.admit(
                self.source,
                "codex",
                "implement",
                backlog or self.backlog(),
                state_root=self.state,
                max_workers=max_workers,
            )

    def native(
        self, host, cwd, prompt, artifacts, *, readonly=False, on_event=None, **kwargs
    ):
        if readonly:
            return {
                "status": "succeeded",
                "quiescent": True,
                "result": {"status": "passed", "summary": "Reviewed", "findings": []},
            }
        task = json.loads(
            prompt.split("\n", 1)[1].split("\n\nEngineering procedure", 1)[0]
        )["task"]
        on_event({"event": "launch", "pid": 123, "invocation": task["id"]})
        for name in task["write_paths"]:
            (Path(cwd) / name).write_text("implemented\n")
        return {
            "status": "succeeded",
            "quiescent": True,
            "result": {
                "status": "implemented",
                "summary": "Done",
                "changed_files": task["write_paths"],
            },
        }

    def controller(self, directory, **kwargs):
        return runner.Controller(
            directory,
            native=self.native,
            command=lambda *a, **k: {
                "status": "succeeded",
                "quiescent": True,
                "exitcode": 0,
            },
            observe_resources=lambda: {"admit": True},
            **kwargs,
        )

    def test_delivered_batch_advances_and_preserves_run_budget_identity(self):
        admission = self.admit()
        owner = project.Project(
            admission["project_dir"],
            controller=self.controller,
            observe_resources=lambda: {"admit": True},
        )
        result = owner.execute()
        self.assertEqual(result["state"], "completed", result)
        self.assertEqual(result["counts"]["delivered"], 2)
        for name in ("one", "two"):
            self.assertEqual(
                (self.source / (name + ".txt")).read_text(), "implemented\n"
            )
        bindings = [i["run_dir"] for i in owner.store.items()]
        self.assertEqual(len(set(bindings)), 2)
        owner.execute()
        self.assertEqual(bindings, [i["run_dir"] for i in owner.store.items()])
        for directory in bindings:
            control = self.controller(directory)
            self.assertEqual(control.store.list_tasks(control.id)[0]["attempt"], 1)

    def test_intake_failure_blocks_without_automatic_replay(self):
        admission = self.admit()
        owner = project.Project(
            admission["project_dir"], observe_resources=lambda: {"admit": True}
        )
        with patch.object(
            runner,
            "start",
            side_effect=runner.RunnerError("partial capture needs reconciliation"),
        ) as start:
            result = owner.execute()
            self.assertEqual(result["state"], "blocked")
            owner.execute()
            self.assertEqual(start.call_count, 1)
            self.assertTrue(all(i["run_dir"] is None for i in owner.store.items()))

    def test_duplicate_cross_host_start_returns_same_project(self):
        first = self.admit()
        second = project.admit(
            self.source, "claude", "implement", self.backlog(), state_root=self.state
        )
        self.assertEqual(first["project_dir"], second["project_dir"])
        self.assertEqual(second["host"], "codex")
        self.assertEqual(second["status"], "existing")

    def test_transient_project_wait_does_not_block_or_spend(self):
        admission = self.admit()
        observations = iter(
            [
                {"admit": False, "reason": "host_cpu_busy"},
                {"admit": True},
                {"admit": True},
            ]
        )
        owner = project.Project(
            admission["project_dir"],
            controller=self.controller,
            observe_resources=lambda: next(observations),
            wait_seconds=0.001,
        )
        self.assertEqual(owner.execute()["state"], "completed")
        self.assertTrue(
            all(
                self.controller(i["run_dir"]).store.list_tasks(
                    self.controller(i["run_dir"]).id
                )[0]["attempt"]
                == 1
                for i in owner.store.items()
            )
        )

    def test_explicit_pause_survives_monitor_entry(self):
        admission = self.admit()
        owner = project.Project(admission["project_dir"], controller=self.controller)
        owner.control("pause")
        self.assertEqual(owner.execute()["state"], "paused")
        self.assertTrue(all(i["run_dir"] is None for i in owner.store.items()))

    def test_app_exit_before_dispatch_is_resumable_without_spend(self):
        admission = self.admit()
        owner = project.Project(admission["project_dir"], controller=self.controller)
        self.assertEqual(
            owner.execute(stop_requested=lambda: True)["state"], "interrupted"
        )
        self.assertTrue(all(i["run_dir"] is None for i in owner.store.items()))

    def test_planner_cannot_weaken_checks_or_expand_paths(self):
        item = self.backlog()["items"][0]
        weakened = self.plan("one")
        weakened["checks"] = [[sys.executable, "-c", "pass"]]
        with self.assertRaisesRegex(runner.RunnerError, "checks"):
            project.validate_item_plan(item, weakened, "implement")
        expanded = self.plan("elsewhere")
        with self.assertRaisesRegex(runner.RunnerError, "scope"):
            project.validate_item_plan(item, expanded, "implement")

    def test_discovery_from_child_is_shared_and_non_creating(self):
        self.assertIsNone(project.discover(self.source, state_root=self.state))
        self.assertFalse(self.state.exists())
        admission = self.admit()
        child = self.source / "nested"
        child.mkdir()
        self.assertEqual(
            project.discover(child, state_root=self.state),
            Path(admission["project_dir"]),
        )

    def test_frozen_sdlc_plan_preserves_different_milestones(self):
        plan = self.plan("one")
        plan["profile"] = "sdlc"
        plan["tasks"] += self.plan("two")["tasks"]
        for index, task in enumerate(plan["tasks"]):
            task["requirements"] = ["REQ-001"]
            task["milestone"] = ["implementation", "documentation"][index]
        backlog = project.normalize_backlog(project.from_plan(plan), "sdlc")
        self.assertEqual(
            [t["milestone"] for t in backlog["items"][0]["plan"]["tasks"]],
            ["implementation", "documentation"],
        )

    def test_cancel_request_replays_after_caller_crash(self):
        admission = self.admit()
        owner = project.Project(admission["project_dir"], controller=self.controller)
        owner.store.set_state("cancelling")  # caller died before child propagation
        self.assertEqual(owner.execute()["state"], "cancelled")
        self.assertTrue(all(i["run_dir"] is None for i in owner.store.items()))

    def test_unresolved_cancellation_stays_nonterminal(self):
        admission = self.admit()
        owner = project.Project(admission["project_dir"])
        owner.store.bind_run("one", str(self.root / "retained-run"))
        owner.store.set_state("cancelling")
        control = Mock()
        control.execute.side_effect = runner.RunnerError("native invocation unresolved")
        control.status.return_value = {"active_tasks": 1}
        owner.controller = lambda *a, **k: control
        self.assertEqual(owner.execute()["state"], "cancelling")
        control.store.cancel_run.assert_called_once()

    def test_unknown_planner_can_reconcile_without_resetting_budget(self):
        backlog = self.backlog()
        del backlog["items"][0]["plan"]
        admission = self.admit(backlog)
        owner = project.Project(admission["project_dir"])
        owner.store.claim_item("one")
        owner.store.finish_item("one", "unknown", reason="planner_effects_unresolved")
        artifacts = Path(admission["project_dir"]) / "planning/one/1/native"
        artifacts.mkdir(parents=True)
        (artifacts / "launch.json").write_text("{}")
        with patch.object(
            project.hosts, "inspect_invocation", return_value={"quiescent": True}
        ):
            owner._reconcile_planners()
        row = owner.store.items()[0]
        self.assertEqual(row["state"], "pending")
        self.assertEqual(row["planning_attempts"], 1)

    def test_unstarted_declarative_hold_does_not_claim_future_scope(self):
        backlog = self.backlog()
        backlog["items"][1]["hold_reason"] = "future_design_decision"
        backlog["items"][1]["write_paths"] = ["one.txt", "two.txt"]
        admission = self.admit(backlog)
        owner = project.Project(
            admission["project_dir"],
            controller=self.controller,
            observe_resources=lambda: {"admit": True},
        )
        outcome = owner.execute()
        self.assertEqual(outcome["state"], "blocked")
        self.assertEqual(outcome["counts"]["delivered"], 1)
        self.assertEqual(owner.store.items()[1]["reason"], "future_design_decision")
        self.assertEqual(owner.store.items()[1]["planning_attempts"], 0)

    def test_disjoint_blocked_run_loads_capture_before_quiescence(self):
        admission = self.admit()
        owner = project.Project(
            admission["project_dir"],
            controller=self.controller,
            observe_resources=lambda: {"admit": True},
        )
        # Complete first batch, then retain its exact run as a blocked-project
        # observation to exercise the real self-contained quiescence boundary.
        owner.execute()
        rows = owner.store.items()
        rows[0]["state"] = "blocked"
        self.assertTrue(owner._independent(rows[1], rows))

    def test_planner_cannot_claim_protected_spec_owner_paths(self):
        spec = self.backlog()["items"][0]
        spec["write_paths"] = ["docs"]
        spec["forbidden_write_paths"] = ["docs/requirements.md", "docs/design.md"]
        for claim in ("docs/requirements.md", "docs/**"):
            candidate = self.plan("one")
            candidate["tasks"][0]["write_paths"] = [claim]
            with self.assertRaisesRegex(runner.RunnerError, "owner-protected"):
                project.validate_item_plan(spec, candidate, "implement")
        candidate["tasks"][0]["write_paths"] = ["docs/guide.md"]
        project.validate_item_plan(spec, candidate, "implement")

    def test_invalid_procedures_are_refused_before_project_admission(self):
        for procedures in (
            [],
            ["sdlc-implement-plan", "sdlc-implement-plan"],
            "sdlc-implement-plan",
            [{}],
        ):
            backlog = self.backlog()
            backlog["items"][0]["plan"]["tasks"][0]["procedures"] = procedures
            with self.assertRaisesRegex(runner.RunnerError, "procedure"):
                self.admit(backlog)
            self.assertFalse(self.state.exists())

    def test_missing_requirement_is_not_accepted(self):
        plan = self.plan("one")
        plan["profile"] = "sdlc"
        plan["tasks"][0].update(requirements=["REQ-001"], milestone="implementation")
        item = project.from_plan(plan)["items"][0]
        item["requirements"].append("REQ-002")
        with self.assertRaisesRegex(runner.RunnerError, "omit"):
            project.validate_item_plan(item, plan, "sdlc")

    def test_unknown_run_reports_retained_claims(self):
        admission = self.admit()
        owner = project.Project(admission["project_dir"])
        owner.store.bind_run("one", str(self.root / "retained-run"))
        owner.store.finish_item("one", "unknown", reason="unresolved_worker")
        control = Mock()
        control.status.return_value = {"active_tasks": 1}
        owner.controller = lambda *a, **k: control
        status = owner.status()
        self.assertEqual(status["active_claims"], 1)
        self.assertEqual(status["native_liveness"], "unobserved")

    def test_plan_requires_independent_review_before_admission(self):
        backlog = self.backlog()
        del backlog["items"][0]["plan"]
        admission = self.admit(backlog)
        calls = []

        def planner(host, cwd, prompt, artifacts, **kwargs):
            calls.append(Path(artifacts).name)
            result = (
                {
                    "status": "planned",
                    "plan_json": json.dumps(self.plan("one")),
                    "reason": "",
                }
                if Path(artifacts).name == "native"
                else {
                    "status": "changes_requested",
                    "summary": "Coverage missing",
                    "findings": [],
                }
            )
            return {"status": "succeeded", "quiescent": True, "result": result}

        owner = project.Project(admission["project_dir"], native=planner)
        owner._plan(owner.store.items()[0], lambda: False)
        self.assertEqual(calls, ["native", "review"])
        self.assertEqual(owner.store.items()[0]["state"], "blocked")
        self.assertIsNone(owner.store.items()[0]["plan"])

    def test_full_shared_capacity_does_not_spend_planning_attempt(self):
        backlog = self.backlog()
        del backlog["items"][0]["plan"]
        admission = self.admit(backlog)
        native = Mock()
        owner = project.Project(admission["project_dir"], native=native, wait_seconds=0)
        capacity = owner._planning_capacity()
        for index in range(8):
            capacity.reserve(str(index) * 64, {"native_owner": index, "host": "claude"})
        owner._plan(owner.store.items()[0], lambda: False)
        native.assert_not_called()
        self.assertEqual(owner.store.items()[0]["planning_attempts"], 0)
        self.assertEqual(owner.store.project()["wait_reason"], "shared_native_capacity")

    def test_pause_before_planning_claim_can_resume_without_reopening_slot(self):
        backlog = self.backlog()
        del backlog["items"][0]["plan"]
        admission = self.admit(backlog)
        owner = project.Project(admission["project_dir"], native=Mock())
        original_claim = owner.store.claim_item
        reservations = []
        pool = owner._planning_capacity()
        reserve = pool.reserve

        def remember(lease_id, *args, **kwargs):
            reservations.append(lease_id)
            return reserve(lease_id, *args, **kwargs)

        reservation_patch = patch.object(pool, "reserve", side_effect=remember)
        pool_patch = patch.object(owner, "_planning_capacity", return_value=pool)
        reservation_patch.start()
        pool_patch.start()
        self.addCleanup(reservation_patch.stop)
        self.addCleanup(pool_patch.stop)

        def pause_before_claim(item_id):
            owner.store.set_state("paused")
            return original_claim(item_id)

        with patch.object(owner.store, "claim_item", side_effect=pause_before_claim):
            owner._plan(owner.store.items()[0], lambda: False)
        owner.native.assert_not_called()
        prior = owner._planning_capacity().lookup(reservations[0])
        self.assertEqual(prior["state"], "released")
        self.assertEqual(owner.store.items()[0]["planning_attempts"], 0)
        owner.store.set_state("active")
        owner.native.return_value = {"status": "blocked", "quiescent": True}
        owner._plan(owner.store.items()[0], lambda: False)
        self.assertEqual(owner.store.items()[0]["planning_attempts"], 1)
        slots = [owner._planning_capacity().lookup(key) for key in reservations]
        self.assertEqual(len(slots), 2)
        self.assertNotEqual(slots[0]["lease_id"], slots[1]["lease_id"])
        self.assertTrue(all(slot["state"] == "released" for slot in slots))

    def test_crash_after_slot_before_claim_reconciles_without_budget_spend(self):
        backlog = self.backlog()
        del backlog["items"][0]["plan"]
        admission = self.admit(backlog)
        owner = project.Project(admission["project_dir"], native=Mock())
        capacity = owner._planning_capacity()
        with (
            patch.object(owner, "_planning_capacity", return_value=capacity),
            patch.object(owner.store, "claim_item", side_effect=RuntimeError("cut")),
            patch.object(capacity, "finish", side_effect=RuntimeError("cut")),
            self.assertRaisesRegex(RuntimeError, "cut"),
        ):
            owner._plan(owner.store.items()[0], lambda: False)
        self.assertEqual(owner.store.items()[0]["planning_attempts"], 0)
        self.assertEqual(len(capacity.active()), 1)
        owner._reconcile_planners()
        self.assertEqual(capacity.active(), [])
        owner.native.return_value = {"status": "blocked", "quiescent": True}
        owner._plan(owner.store.items()[0], lambda: False)
        self.assertEqual(owner.store.items()[0]["planning_attempts"], 1)
        self.assertEqual(owner.store.items()[0]["planning_attempts"], 1)

    def test_one_slot_covers_sequential_planner_and_review(self):
        backlog = self.backlog()
        del backlog["items"][0]["plan"]
        admission = self.admit(backlog)
        calls = []

        def native(host, cwd, prompt, artifacts, **kwargs):
            slots = owner._planning_capacity().active()
            self.assertEqual(len(slots), 1)
            self.assertEqual(slots[0]["owner"]["role"], "planning")
            calls.append(slots[0]["lease_id"])
            result = (
                {
                    "status": "planned",
                    "plan_json": json.dumps(self.plan("one")),
                    "reason": "",
                }
                if Path(artifacts).name == "native"
                else {"status": "passed", "summary": "Reviewed", "findings": []}
            )
            return {"status": "succeeded", "quiescent": True, "result": result}

        owner = project.Project(admission["project_dir"], native=native)
        owner._plan(owner.store.items()[0], lambda: False)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(owner._planning_capacity().active(), [])
        self.assertEqual(owner.store.items()[0]["state"], "ready")

    def test_unresolved_planner_retains_slot_until_exact_reconciliation(self):
        backlog = self.backlog()
        del backlog["items"][0]["plan"]
        admission = self.admit(backlog)

        def native(host, cwd, prompt, artifacts, **kwargs):
            artifacts.mkdir(parents=True)
            (artifacts / "launch.json").write_text("{}")
            return {"status": "unknown", "quiescent": False}

        owner = project.Project(admission["project_dir"], native=native)
        owner._plan(owner.store.items()[0], lambda: False)
        self.assertEqual(owner.store.items()[0]["state"], "unknown")
        self.assertEqual(len(owner._planning_capacity().active()), 1)
        with patch.object(
            project.hosts, "inspect_invocation", return_value={"quiescent": False}
        ):
            owner._reconcile_planners()
        self.assertEqual(len(owner._planning_capacity().active()), 1)
        with patch.object(
            project.hosts, "inspect_invocation", return_value={"quiescent": True}
        ):
            owner._reconcile_planners()
        self.assertEqual(owner._planning_capacity().active(), [])
        self.assertEqual(owner.store.items()[0]["planning_attempts"], 1)

    def test_passed_plan_review_with_findings_is_refused(self):
        backlog = self.backlog()
        del backlog["items"][0]["plan"]
        admission = self.admit(backlog)

        def native(host, cwd, prompt, artifacts, **kwargs):
            result = (
                {
                    "status": "planned",
                    "plan_json": json.dumps(self.plan("one")),
                    "reason": "",
                }
                if Path(artifacts).name == "native"
                else {
                    "status": "passed",
                    "summary": "Review",
                    "findings": [
                        {
                            "path": "plan.json",
                            "line": 1,
                            "severity": "high",
                            "message": "Accepted criterion omitted",
                        }
                    ],
                }
            )
            return {"status": "succeeded", "quiescent": True, "result": result}

        owner = project.Project(admission["project_dir"], native=native)
        owner._plan(owner.store.items()[0], lambda: False)
        self.assertEqual(owner.store.items()[0]["state"], "blocked")
        self.assertIsNone(owner.store.items()[0]["plan"])

    def test_real_quiescent_blocked_item_does_not_stop_independent_batch(self):
        backlog = self.backlog()
        backlog["items"][1]["dependencies"] = []
        admission = self.admit(backlog)

        def native(host, cwd, prompt, artifacts, **kwargs):
            if not kwargs.get("readonly") and '"task-one"' in prompt:
                receipt = hosts.run_command(
                    [sys.executable, "-c", "pass"], cwd, artifacts, 10
                )
                return {
                    **receipt,
                    "status": "blocked",
                    "reason": "task_needs_attention",
                }
            return self.native(host, cwd, prompt, artifacts, **kwargs)

        def controller(directory, **kwargs):
            return runner.Controller(
                directory,
                native=native,
                command=lambda *a, **k: {
                    "status": "succeeded",
                    "quiescent": True,
                    "exitcode": 0,
                },
                observe_resources=lambda: {"admit": True},
                **kwargs,
            )

        owner = project.Project(
            admission["project_dir"],
            controller=controller,
            observe_resources=lambda: {"admit": True},
        )
        result = owner.execute()
        self.assertEqual(result["state"], "blocked")
        self.assertEqual(result["counts"]["blocked"], 1)
        self.assertEqual(result["counts"]["delivered"], 1)
        self.assertFalse((self.source / "one.txt").exists())
        self.assertEqual((self.source / "two.txt").read_text(), "implemented\n")


if __name__ == "__main__":
    unittest.main()
