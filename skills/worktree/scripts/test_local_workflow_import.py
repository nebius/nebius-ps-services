"""Real disposable migration/intake joins; no native execution or old-run effects."""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import os
import sys
import unittest
from unittest.mock import patch

from local_workflow import legacy, runner
import test_local_workflow_legacy as fixtures


class ImportIntakeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = fixtures.MigrationTests(methodName="runTest")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.project = self.fixture.project
        environment = patch.dict(
            os.environ,
            {"LOCAL_WORKFLOW_STATE_HOME": str(self.fixture.root / "registry")},
        )
        environment.start()
        self.addCleanup(environment.stop)
        self.state = self.fixture.home / "local-workflows"

    def plan(self, count: int = 1) -> dict:
        return {
            "schema": "local-workflow/plan-v1",
            "profile": "implement",
            "objective": "Complete retained implementation",
            "tasks": [
                {
                    "id": f"task-{number}",
                    "goal": f"Complete result {number}",
                    "depends_on": [],
                    "write_paths": [f"result-{number}.txt"],
                    "checks": [],
                    "max_attempts": 3,
                    "timeout_seconds": 30,
                }
                for number in range(count)
            ],
            "checks": [[sys.executable, "-c", "print('verified')"]],
        }

    def migrate(self) -> str:
        prepared = self.fixture.prepared()
        return legacy.cutover(prepared, self.fixture.observation(prepared))["receipt"]

    def start(
        self,
        receipt: str,
        *,
        plan: dict | None = None,
        mapping: dict | None = None,
        state: Path | None = None,
        host: str = "codex",
        max_workers: int = 8,
        new_task_ids=(),
        admission_key=None,
    ) -> dict:
        return runner.start(
            self.project,
            host,
            "implement",
            plan or self.plan(),
            state_root=state or self.state,
            migration_receipt=receipt,
            task_budget_map=mapping or {"task-0": "task"},
            max_workers=max_workers,
            new_task_ids=new_task_ids,
            admission_key=admission_key,
        )

    def assert_budget(
        self, result: dict, task: str = "task-0", consumed: int = 2
    ) -> None:
        control = runner.Controller(result["run_dir"])
        row = control.store.get_task(control.id, task)
        self.assertEqual(row["attempt"], consumed)
        self.assertEqual(row["status"], "pending")
        run = control.store.get_run(control.id)
        self.assertEqual(run["metadata"]["import_attempts"][task], consumed)
        self.assertFalse(
            run["metadata"]["import_budget_evidence"][task]["acceptance_credit"]
        )

    def second_budget(self) -> None:
        path = self.fixture.run / "repairs/second.json"
        self.fixture.write(path, {"consumed": 1, "limit": 3})
        self.fixture.manifest["expected_records"].append(self.fixture.record(path))
        self.fixture.manifest["budgets"].append(
            {
                "id": "second",
                "consumed": 1,
                "limit": 3,
                "remaining": 2,
                "eligible": True,
                "evidence": [str(path)],
                "consumed_from": {
                    "path": str(path),
                    "pointer": "/consumed",
                    "measure": "integer",
                },
                "limit_from": {
                    "path": str(path),
                    "pointer": "/limit",
                    "measure": "integer",
                },
            }
        )

    def test_exact_same_plan_reuses_run_without_resetting_attempts(self) -> None:
        receipt = self.migrate()
        first = self.start(receipt)
        second = self.start(receipt)
        self.assertEqual(first["run_id"], second["run_id"])
        self.assertEqual(first["run_dir"], second["run_dir"])
        self.assertEqual(second["reconciliation"], "original migration intake")
        self.assert_budget(second)
        self.assertEqual(
            runner.discover(self.project, "codex", state_root=self.state),
            Path(first["run_dir"]),
        )

    def test_same_budget_cannot_be_consumed_from_another_host_home(self) -> None:
        receipt = self.migrate()
        first = self.start(receipt)
        other = self.fixture.root / "other-host" / "local-workflows"
        with self.assertRaisesRegex(runner.RunnerError, "another successor intake"):
            self.start(receipt, state=other, host="claude")
        self.assert_budget(first)
        self.assertFalse((other / "runs").exists())

    def test_duplicate_budget_mapping_is_rejected_before_run_creation(self) -> None:
        receipt = self.migrate()
        with self.assertRaisesRegex(legacy.MigrationError, "duplicated"):
            self.start(
                receipt, plan=self.plan(2), mapping={"task-0": "task", "task-1": "task"}
            )
        self.assertFalse((self.state / "runs").exists())

    def test_exhausted_budget_cannot_be_imported(self) -> None:
        source = self.fixture.run / "repairs/task.json"
        record = json.loads(source.read_bytes())
        record["attempts"].append({"result": "failed"})
        self.fixture.write(source, record)
        self.fixture.refreeze(source)
        self.fixture.manifest["budgets"][0].update(
            consumed=3, remaining=0, eligible=False
        )
        receipt = self.migrate()
        with self.assertRaisesRegex(legacy.MigrationError, "exhausted or ineligible"):
            self.start(receipt)
        self.assertFalse((self.state / "runs").exists())

    def test_plan_cannot_change_original_attempt_limit(self) -> None:
        receipt = self.migrate()
        plan = self.plan()
        plan["tasks"][0]["max_attempts"] = 5
        with self.assertRaisesRegex(runner.RunnerError, "original frozen limit"):
            self.start(receipt, plan=plan)

    def test_every_task_needs_an_original_mapping(self) -> None:
        receipt = self.migrate()
        with self.assertRaisesRegex(runner.RunnerError, "Every retained task"):
            self.start(receipt, plan=self.plan(2))

    def test_explicit_fresh_task_keeps_retained_spending_and_own_budget(self) -> None:
        receipt = self.migrate()
        first = self.start(
            receipt, plan=self.plan(2), new_task_ids=["task-1"], admission_key="a" * 64
        )
        self.assert_budget(first)
        control = runner.Controller(first["run_dir"])
        fresh = control.store.get_task(control.id, "task-1")
        self.assertEqual(
            (fresh["attempt"], fresh["max_attempts"], fresh["status"]),
            (0, 3, "pending"),
        )
        metadata = control.store.get_run(control.id)["metadata"]
        self.assertEqual(metadata["new_task_ids"], ["task-1"])
        self.assertEqual(set(metadata["import_attempts"]), {"task-0"})
        self.assertNotIn("task-1", metadata["import_budget_evidence"])
        keyed = runner.read_json(self.state / "admissions" / ("a" * 64 + ".json"))
        self.assertEqual(keyed["identity"]["new_task_ids"], ["task-1"])
        budget_reservations = list((Path(receipt).parent / "successors").glob("*.json"))
        self.assertEqual(len(budget_reservations), 1)
        self.assertEqual(
            runner.read_json(budget_reservations[0])["identity"]["new_task_ids"],
            ["task-1"],
        )
        with patch.object(
            runner.workspace,
            "capture",
            side_effect=AssertionError("no duplicate capture"),
        ):
            replay = self.start(
                receipt,
                plan=self.plan(2),
                new_task_ids=("task-1",),
                admission_key="a" * 64,
            )
        self.assertEqual(first["run_id"], replay["run_id"])
        self.assert_budget(replay)
        self.assertEqual(control.store.get_task(control.id, "task-1")["attempt"], 0)

    def test_fresh_task_can_coexist_with_zero_spent_ten_attempt_retained_budget(
        self,
    ) -> None:
        self.second_budget()
        source = self.fixture.run / "repairs/second.json"
        self.fixture.write(source, {"consumed": 0, "limit": 10})
        self.fixture.refreeze(source)
        self.fixture.manifest["budgets"][-1].update(consumed=0, limit=10, remaining=10)
        receipt = self.migrate()
        plan = self.plan(2)
        plan["tasks"][0]["max_attempts"] = 10
        result = self.start(
            receipt, plan=plan, mapping={"task-0": "second"}, new_task_ids=["task-1"]
        )
        self.assert_budget(result, consumed=0)
        control = runner.Controller(result["run_dir"])
        self.assertEqual(
            [task["max_attempts"] for task in control.store.list_tasks(control.id)],
            [10, 3],
        )
        self.assertEqual(
            [task["attempt"] for task in control.store.list_tasks(control.id)], [0, 0]
        )

    def test_new_task_ids_reject_unknown_overlap_duplicate_and_nonsequence(
        self,
    ) -> None:
        receipt = self.migrate()
        for fresh in (["absent"], ["task-0", "task-1"], ["task-1", "task-1"], "task-1"):
            with (
                self.subTest(new_task_ids=fresh),
                self.assertRaises(runner.RunnerError),
            ):
                self.start(receipt, plan=self.plan(2), new_task_ids=fresh)
        self.assertFalse((self.state / "runs").exists())
        self.assertFalse((Path(receipt).parent / "successors").exists())

    def test_fresh_task_cannot_request_retained_ten_attempt_policy(self) -> None:
        receipt = self.migrate()
        plan = self.plan(2)
        plan["tasks"][1]["max_attempts"] = 10
        with self.assertRaisesRegex(runner.RunnerError, "at most three"):
            self.start(receipt, plan=plan, new_task_ids=["task-1"])
        self.assertFalse((self.state / "runs").exists())

    def test_new_task_ids_require_receipt(self) -> None:
        with self.assertRaisesRegex(runner.RunnerError, "migration receipt"):
            runner.start(
                self.project,
                "codex",
                "implement",
                self.plan(),
                state_root=self.state,
                new_task_ids=["task-0"],
            )

    def test_replay_cannot_rename_explicit_fresh_task(self) -> None:
        receipt = self.migrate()
        first = self.start(
            receipt, plan=self.plan(2), new_task_ids=["task-1"], admission_key="b" * 64
        )
        changed = self.plan(2)
        changed["tasks"][1]["id"] = "other-fresh"
        with self.assertRaisesRegex(runner.RunnerError, "another successor intake"):
            self.start(
                receipt,
                plan=changed,
                new_task_ids=["other-fresh"],
                admission_key="b" * 64,
            )
        self.assert_budget(first)
        control = runner.Controller(first["run_dir"])
        self.assertEqual(
            [task["id"] for task in control.store.list_tasks(control.id)],
            ["task-0", "task-1"],
        )

    def test_replay_cannot_swap_task_budget_mapping(self) -> None:
        self.second_budget()
        receipt = self.migrate()
        plan = self.plan(2)
        first = self.start(
            receipt, plan=plan, mapping={"task-0": "task", "task-1": "second"}
        )
        with self.assertRaisesRegex(runner.RunnerError, "another successor intake"):
            self.start(
                receipt, plan=plan, mapping={"task-0": "second", "task-1": "task"}
            )
        self.assert_budget(first)
        self.assert_budget(first, "task-1", 1)

    def test_replay_cannot_change_worker_ceiling(self) -> None:
        receipt = self.migrate()
        first = self.start(receipt, max_workers=2)
        with self.assertRaisesRegex(runner.RunnerError, "another successor intake"):
            self.start(receipt, max_workers=8)
        self.assert_budget(first)

    def test_replay_cannot_change_plan(self) -> None:
        receipt = self.migrate()
        first = self.start(receipt)
        changed = self.plan()
        changed["objective"] = "Different retained task objective"
        with self.assertRaisesRegex(runner.RunnerError, "another successor intake"):
            self.start(receipt, plan=changed)
        self.assert_budget(first)

    def test_interruption_after_release_copy_reuses_exact_private_release(self) -> None:
        receipt = self.migrate()
        original = runner.pin_release

        def crash(*args):
            original(*args)
            raise RuntimeError("fixture crash after release")

        with patch.object(runner, "pin_release", side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, "after release"):
                self.start(receipt)
        result = self.start(receipt)
        self.assert_budget(result)
        self.assertEqual(len(list((self.state / "runs").iterdir())), 1)

    def test_interruption_after_complete_capture_reuses_it(self) -> None:
        receipt = self.migrate()
        original = runner.workspace.capture

        def crash(*args):
            original(*args)
            raise RuntimeError("fixture crash after capture")

        with patch.object(runner.workspace, "capture", side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, "after capture"):
                self.start(receipt)
        with patch.object(
            runner.workspace, "capture", side_effect=AssertionError("duplicate capture")
        ):
            result = self.start(receipt)
        self.assert_budget(result)

    def test_interruption_after_database_before_run_config_reuses_attempts(
        self,
    ) -> None:
        receipt = self.migrate()
        write = runner.write_json

        def crash(path, value):
            if Path(path).name == "run.json":
                raise RuntimeError("fixture crash before run config")
            write(path, value)

        with patch.object(runner, "write_json", side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, "before run config"):
                self.start(receipt)
        result = self.start(receipt)
        self.assert_budget(result)

    def test_interruption_after_run_config_restores_current_project_pointer(
        self,
    ) -> None:
        receipt = self.migrate()
        write = runner.write_json

        def crash(path, value):
            if Path(path).parent == self.state / "projects":
                raise RuntimeError("fixture crash before current pointer")
            write(path, value)

        with patch.object(runner, "write_json", side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, "before current pointer"):
                self.start(receipt)
        result = self.start(receipt)
        self.assertEqual(
            runner.discover(self.project, "codex", state_root=self.state),
            Path(result["run_dir"]),
        )
        self.assert_budget(result)

    def test_incomplete_capture_is_retained_and_never_claimed_created(self) -> None:
        receipt = self.migrate()

        def crash(source, directory):
            (Path(directory) / "workspace").mkdir(mode=0o700)
            (Path(directory) / "workspace" / "partial.txt").write_text(
                "original partial effect\n"
            )
            raise RuntimeError("fixture interrupted capture")

        with patch.object(runner.workspace, "capture", side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, "interrupted capture"):
                self.start(receipt)
        directory = next((self.state / "runs").iterdir())
        with self.assertRaises(
            (OSError, runner.RunnerError, runner.workspace.WorkspaceError)
        ):
            self.start(receipt)
        self.assertEqual(
            (directory / "workspace/partial.txt").read_text(),
            "original partial effect\n",
        )
        self.assertFalse((directory / "run.json").exists())

    def test_reservation_receipt_or_run_id_corruption_refuses(self) -> None:
        receipt = self.migrate()
        first = self.start(receipt)
        reservation = next((Path(receipt).parent / "successors").glob("*.json"))
        original = json.loads(reservation.read_bytes())
        for change in (
            {"receipt_sha256": "0" * 64},
            {"run_id": "../../outside"},
            {"schema": "different-schema"},
        ):
            with self.subTest(change=change):
                modified = deepcopy(original)
                modified.update(change)
                runner.write_json(reservation, modified)
                with self.assertRaises(runner.RunnerError):
                    self.start(receipt)
                runner.write_json(reservation, original)
        self.assert_budget(first)


if __name__ == "__main__":
    unittest.main()
