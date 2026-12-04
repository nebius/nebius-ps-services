"""Crash-boundary recovery with real SQLite, Git candidates and file publication.

No native agent is launched. A short owned Python process supplies genuine local
terminal evidence for interrupted integration attempts; review decisions are
explicit fixture inputs at the durable-operation-result boundary.
"""

from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from local_workflow import hosts, runner, workspace


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="local-recovery-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        environment = patch.dict(
            os.environ, {"LOCAL_WORKFLOW_STATE_HOME": str(self.root / "registry")}
        )
        environment.start()
        self.addCleanup(environment.stop)
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "README.md").write_text("unrelated original\n")
        (self.source / "shared.txt").write_text("original\n")

    def controller(self, directory):
        return runner.Controller(
            directory,
            native=Mock(side_effect=AssertionError("Recovery launched a native agent")),
            command=Mock(side_effect=AssertionError("Recovery repeated qualification")),
            observe_resources=lambda: {"admit": True},
        )

    def create(self, paths):
        plan = {
            "schema": "local-workflow/plan-v1",
            "profile": "implement",
            "objective": "Exercise interrupted publication",
            "tasks": [
                {
                    "id": "task",
                    "goal": "Produce the scoped candidate",
                    "write_paths": paths,
                    "checks": [],
                    "max_attempts": 2,
                    "timeout_seconds": 30,
                }
            ],
            "checks": [[sys.executable, "-c", "pass"]],
        }
        created = runner.start(
            self.source,
            "codex",
            "implement",
            plan,
            state_root=self.root / "state",
        )
        control = self.controller(Path(created["run_dir"]))
        run = control.store.get_run(control.id)
        control.capture = runner.read_json(run["metadata"]["capture_path"])
        owner = control.store.claim_owner(
            control.id,
            "original-controller",
            expected_generation=run["owner_generation"],
        )
        control.generation = owner["owner_generation"]
        control.store.set_run_state(
            control.id, "active", expected_generation=control.generation
        )
        task = control.store.reserve_ready(
            control.id, 1, expected_generation=control.generation
        )[0]
        return control, task

    def record_local_terminal(self, control, task, checkout):
        artifacts = control.directory / "attempts" / "task-1"
        stage = artifacts / "fixture-check"
        control._stage(stage, "fixture_check", checkout)
        terminal = hosts.run_command(
            [sys.executable, "-c", "pass"], checkout, stage, 30
        )
        self.assertEqual(terminal["status"], "succeeded")
        self.assertTrue(hosts.inspect_invocation(stage)["quiescent"])
        control.store.record_launch(
            control.id,
            "task",
            1,
            runner.read_json(stage / "launch.json"),
            reservation_nonce=task["reservation_nonce"],
            owner_generation=task["owner_generation"],
        )
        return artifacts

    def pending_delivery(self):
        control, task = self.create(["first.txt", "second.txt"])
        checkout = workspace.create_task(control.capture, "task", 1)
        for name in task["write_paths"]:
            (checkout / name).write_text(name + " candidate\n")
        candidate = workspace.finish_task(
            control.capture, checkout, "task", task["write_paths"]
        )
        integrated = workspace.integrate_task(control.capture, candidate)
        self.assertEqual(integrated["status"], "integrated")
        self.record_local_terminal(control, task, checkout)
        control.store.complete_task(
            control.id,
            "task",
            1,
            "succeeded",
            {**integrated, "candidate": candidate, "quiescent": True},
            reservation_nonce=task["reservation_nonce"],
            owner_generation=task["owner_generation"],
        )
        prepared = workspace.prepare_delivery(
            control.capture, control.directory, writer_state=control._quiescence()
        )
        self.assertEqual(prepared["status"], "prepared")
        operation = control.store.begin_operation(
            control.id,
            "delivery-interrupted",
            "delivery",
            {
                "prepared": prepared,
                "checks": {
                    "status": "passed",
                    "fingerprint": workspace.fingerprint(
                        Path(prepared["candidate_path"])
                    ),
                },
            },
            expected_generation=control.generation,
        )
        # The effect intent is durable but publication never started. Resume must
        # reactivate before asking its own authority callback to allow replay.
        control.store.set_run_state(
            control.id, "paused", expected_generation=control.generation
        )
        return control, operation, prepared

    def test_delivery_review_findings_block_even_with_passed_status(self):
        control, operation, prepared = self.pending_delivery()
        control.store.set_run_state(
            control.id, "active", expected_generation=control.generation
        )
        control._finish_effect(operation["operation_id"], {"status": "fixture_closed"})
        candidate = Path(prepared["candidate_path"])
        review = {
            "status": "passed",
            "findings": ["The conflict resolution loses the destination edit"],
            "quiescent": True,
            "fingerprint": workspace.fingerprint(candidate),
        }
        # The resolved-candidate and review are explicit fixture seams. Real
        # SQLite task admission and publication source remain independently held.
        with (
            patch.object(
                workspace,
                "prepare_delivery",
                return_value={**prepared, "resolves": "fixture-conflict"},
            ),
            patch.object(
                control,
                "_checks",
                return_value={
                    "status": "passed",
                    "quiescent": True,
                    "fingerprint": review["fingerprint"],
                },
            ),
            patch.object(control, "_review", return_value=review),
            patch.object(workspace, "apply_delivery") as publish,
        ):
            result = control.deliver()
        self.assertEqual(result["status"], "changes_requested")
        self.assertEqual(result["findings"], review["findings"])
        self.assertEqual(control.store.get_run(control.id)["state"], "blocked")
        self.assertFalse((self.source / "first.txt").exists())
        publish.assert_not_called()

    def test_paused_pending_delivery_replay_uses_fresh_authority(self):
        original, operation, _ = self.pending_delivery()
        resumed = self.controller(original.directory)
        apply = workspace.apply_delivery
        decisions = []

        def observed_apply(capture, prepared, **kwargs):
            callback = kwargs["authority_check"]
            self.assertTrue(callable(callback))

            def observed_authority():
                allowed = callback()
                decisions.append(allowed)
                return allowed

            return apply(
                capture, prepared, **{**kwargs, "authority_check": observed_authority}
            )

        with patch.object(
            workspace, "apply_delivery", side_effect=observed_apply
        ) as replay:
            resumed.execute(retry_blocked=False)
        replay.assert_called_once()
        self.assertTrue(decisions)
        self.assertTrue(all(decisions))
        self.assertEqual(resumed.store.get_run(resumed.id)["state"], "completed")
        completed = resumed.store.operations(resumed.id)[0]
        self.assertEqual(completed["operation_id"], operation["operation_id"])
        self.assertEqual(completed["state"], "completed")
        self.assertEqual(completed["result"]["status"], "delivered")
        self.assertTrue(completed["result"]["reconciliation"])
        self.assertEqual(
            (self.source / "first.txt").read_text(), "first.txt candidate\n"
        )
        self.assertEqual(
            (self.source / "second.txt").read_text(), "second.txt candidate\n"
        )
        resumed.native.assert_not_called()
        resumed.command.assert_not_called()

    def test_cancel_during_pending_delivery_stops_effects_until_reconciled(self):
        original, operation, prepared = self.pending_delivery()
        resumed = self.controller(original.directory)
        publish = workspace._publish_file
        published = []

        def cancel_after_first_file(*args, **kwargs):
            publish(*args, **kwargs)
            published.append(args[1])
            resumed.store.cancel_run(resumed.id, expected_generation=resumed.generation)

        with patch.object(
            workspace, "_publish_file", side_effect=cancel_after_first_file
        ):
            with self.assertRaisesRegex(
                workspace.WorkspaceError, "authority.*cancelled"
            ):
                resumed.execute(retry_blocked=False)
        self.assertEqual(published, ["first.txt"])
        self.assertEqual(
            (self.source / "first.txt").read_text(), "first.txt candidate\n"
        )
        self.assertFalse((self.source / "second.txt").exists())
        self.assertEqual(
            (self.source / "README.md").read_text(), "unrelated original\n"
        )
        self.assertEqual(resumed.store.get_run(resumed.id)["state"], "cancelling")
        pending = resumed.store.operations(resumed.id, pending_only=True)
        self.assertEqual(
            [row["operation_id"] for row in pending], [operation["operation_id"]]
        )
        self.assertEqual(pending[0]["payload"], operation["payload"])
        journal = Path(prepared["candidate_path"]).parent / "journal.json"
        before_journal = journal.read_bytes()
        self.assertEqual(runner.read_json(journal)["status"], "applying")
        self.assertFalse((journal.parent / "result.json").exists())
        # A human edit after cancellation must survive subsequent reconciliation.
        (self.source / "first.txt").write_text("human follow-up\n")
        before_source = workspace.fingerprint(self.source)
        reconciled = self.controller(original.directory)
        with (
            patch.object(
                workspace,
                "apply_delivery",
                side_effect=AssertionError("Cancelled publication replayed"),
            ),
            patch.object(
                workspace,
                "_publish_file",
                side_effect=AssertionError("Cancelled publication wrote a file"),
            ),
        ):
            reconciled.execute(retry_blocked=False)
        self.assertEqual(workspace.fingerprint(self.source), before_source)
        self.assertEqual(journal.read_bytes(), before_journal)
        self.assertEqual(
            reconciled.store.operations(reconciled.id, pending_only=True), []
        )
        completed = reconciled.store.operations(reconciled.id)[0]
        self.assertEqual(completed["result"]["status"], "cancelled")
        self.assertTrue(completed["result"]["partial_effects_possible"])
        self.assertEqual(
            completed["result"]["reconciliation"]["original_payload"],
            operation["payload"],
        )
        self.assertEqual(reconciled.store.get_run(reconciled.id)["state"], "cancelled")
        resumed.native.assert_not_called()
        reconciled.native.assert_not_called()
        reconciled.command.assert_not_called()

    def interrupted_integration(self, outcome):
        control, task = self.create(["shared.txt"])
        checkout = workspace.create_task(control.capture, "task", 1)
        peer = workspace.create_task(control.capture, "accepted-peer", 1)
        (checkout / "shared.txt").write_text("task choice\n")
        (peer / "shared.txt").write_text("accepted peer choice\n")
        candidate = workspace.finish_task(
            control.capture, checkout, "task", ["shared.txt"]
        )
        accepted = workspace.finish_task(
            control.capture, peer, "accepted-peer", ["shared.txt"]
        )
        self.assertEqual(
            workspace.integrate_task(control.capture, accepted)["status"], "integrated"
        )
        operation = control.store.begin_operation(
            control.id,
            "integrate-task-1",
            "integration",
            {"task_id": "task", "attempt": 1, "candidate": candidate},
            expected_generation=control.generation,
        )
        conflict = workspace.integrate_task(control.capture, candidate)
        self.assertEqual(conflict["status"], "conflict")
        self.assertEqual(conflict["conflict_paths"], ["shared.txt"])
        artifacts = self.record_local_terminal(control, task, checkout)
        decision = {
            **conflict,
            "status": outcome,
            "quiescent": True,
            "reason": "fixture review requires an explicit shared-file decision",
        }
        control.store.finish_operation(
            control.id,
            operation["operation_id"],
            decision,
            expected_generation=control.generation,
        )
        result = {
            **decision,
            "candidate": candidate,
            "diagnostic": "durable completion retained",
        }
        runner.write_json(
            artifacts / "completion.json",
            {
                "reservation_nonce": task["reservation_nonce"],
                "status": "blocked",
                "result": result,
            },
        )
        self.assertEqual(
            control.store.get_task(control.id, "task")["status"], "running"
        )
        return control, operation, candidate, result

    def assert_completed_integration_reconciles(self, outcome):
        original, operation, candidate, result = self.interrupted_integration(outcome)
        integration = Path(original.capture["integration_path"])
        before_integration = workspace.fingerprint(integration)
        before_source = workspace.fingerprint(self.source)
        original_operation = original.store.operations(original.id)[0]
        resumed = self.controller(original.directory)
        with patch.object(
            workspace,
            "integrate_task",
            side_effect=AssertionError("Completed integration replayed"),
        ):
            resumed.execute(retry_blocked=False)
            # A second continuation must not remain stuck on the completed
            # operation, invent acceptance or launch another attempt.
            resumed.execute(retry_blocked=False)
        task = resumed.store.get_task(resumed.id, "task")
        self.assertEqual(task["status"], "blocked")
        self.assertEqual(task["attempt"], 1)
        self.assertEqual(task["result"]["status"], outcome)
        self.assertEqual(task["result"]["candidate"], candidate)
        self.assertEqual(task["result"]["diagnostic"], result["diagnostic"])
        self.assertEqual(
            task["result"]["reconciliation"], {"all_started_stages_terminal": True}
        )
        self.assertEqual(resumed.store.operations(resumed.id), [original_operation])
        self.assertEqual(original_operation["operation_id"], operation["operation_id"])
        self.assertEqual(resumed.store.get_run(resumed.id)["state"], "blocked")
        self.assertEqual(workspace.fingerprint(integration), before_integration)
        self.assertEqual(workspace.fingerprint(self.source), before_source)
        resumed.native.assert_not_called()
        resumed.command.assert_not_called()

    def test_completed_blocked_integration_reconciles_durable_completion(self):
        self.assert_completed_integration_reconciles("blocked")

    def test_completed_changes_requested_integration_reconciles_durable_completion(
        self,
    ):
        self.assert_completed_integration_reconciles("changes_requested")


if __name__ == "__main__":
    unittest.main()
