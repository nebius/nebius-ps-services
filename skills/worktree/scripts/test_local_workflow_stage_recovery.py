"""Retained-candidate task pipeline with real Git and explicit process seams.

These tests supply an admitted recovery task contract directly. The amendment
transaction and process-closure proof are tested by their owning modules.
"""

from pathlib import Path
import copy
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

from local_workflow import runner, workspace


class StageRecoveryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="local-stage-recovery-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        environment = patch.dict(
            os.environ, {"LOCAL_WORKFLOW_STATE_HOME": str(self.root / "registry")}
        )
        environment.start()
        self.addCleanup(environment.stop)
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "README.md").write_text("original\n")
        self.checks = [
            [sys.executable, "-B", "-c", f"print({number})"] for number in (1, 2)
        ]
        plan = {
            "schema": "local-workflow/plan-v1",
            "profile": "implement",
            "objective": "Retain the completed candidate",
            "tasks": [
                {
                    "id": "one",
                    "goal": "Write result.txt",
                    "write_paths": ["result.txt"],
                    "checks": self.checks,
                    "max_attempts": 3,
                }
            ],
            "checks": [[sys.executable, "-B", "-c", "print('combined')"]],
        }
        admitted = runner.start(
            self.source, "codex", "implement", plan, state_root=self.root / "state"
        )
        self.directory = Path(admitted["run_dir"])
        self.calls = []
        self.failed_check = False

        def command(argv, cwd, artifacts, timeout, **kwargs):
            self.calls.append(("check", argv))
            self.assertEqual((Path(cwd) / "result.txt").read_text(), "retained\n")
            return {
                "status": "failed" if self.failed_check else "succeeded",
                "quiescent": True,
                "terminal": True,
                "exitcode": 1 if self.failed_check else 0,
                "reason": "command_failed" if self.failed_check else "exited",
            }

        def native(host, cwd, prompt, artifacts, **kwargs):
            self.calls.append(("native", kwargs["readonly"]))
            self.assertTrue(
                kwargs["readonly"], "validation-only must not launch a coding worker"
            )
            if kwargs.get("on_event"):
                kwargs["on_event"](
                    {"event": "launch", "pid": 123, "invocation": "review-fixture"}
                )
            return {
                "status": "succeeded",
                "quiescent": True,
                "result": {"status": "passed", "summary": "Reviewed", "findings": []},
            }

        self.control = runner.Controller(
            self.directory,
            native=native,
            command=command,
            observe_resources=lambda: {"admit": True},
        )
        run = self.control.store.get_run(self.control.id)
        self.control.capture = runner.read_json(run["metadata"]["capture_path"])
        owner = self.control.store.claim_owner(
            self.control.id,
            "fixture-owner",
            expected_generation=run["owner_generation"],
        )
        self.control.generation = owner["owner_generation"]
        (prior,) = self.control.store.reserve_ready(
            self.control.id, 1, expected_generation=self.control.generation
        )
        checkout = workspace.create_task(self.control.capture, "one", prior["attempt"])
        (checkout / "result.txt").write_text("retained\n")
        finished = workspace.finish_task(
            self.control.capture, checkout, "one", prior["write_paths"]
        )
        self.original_result = {
            "status": "blocked",
            "reason": "review_unavailable",
            "quiescent": True,
            "candidate": finished,
        }
        self.control.store.complete_task(
            self.control.id,
            "one",
            1,
            "blocked",
            self.original_result,
            **self.control._authority(prior),
        )
        self.seed = workspace.salvage_candidate(
            self.control.capture,
            checkout,
            "one",
            prior["write_paths"],
            observed_quiescent=True,
            expected_fingerprint=finished["candidate_fingerprint"],
        )
        self.control.store.retry_task(
            self.control.id, "one", expected_generation=self.control.generation
        )
        lease = self.control._reserve_capacity(
            {
                "run_id": self.control.id,
                "task_id": "one",
                "attempt": 2,
                "role": "task",
                "host": "codex",
            }
        )
        (self.task,) = self.control.store.reserve_ready(
            self.control.id,
            1,
            expected_generation=self.control.generation,
            task_id="one",
            capacity_lease=lease,
        )
        self.task["recovery"] = {
            "amendment_id": "fixture-amendment",
            "mode": "validation_only",
            "seed": self.seed,
            "checks_digest": runner.digest(self.checks),
            "from_attempt": 1,
            "added_paths": [],
            "authorization": {
                "reason": "Retain original candidate",
                "evidence": "fixture original stopped result",
            },
        }

    def test_prompt_retains_original_goal_and_declares_only_approved_path_exception(
        self,
    ):
        task = copy.deepcopy(self.task)
        original = "Repair only result.txt; do not change checks."
        task["goal"] = original
        task["write_paths"].append("support.py")
        task["recovery"]["mode"] = "coding"
        task["recovery"]["added_paths"] = ["support.py"]
        task["recovery"]["authorization"] = {
            "reason": "Correct the observed support collision",
            "evidence": "retained diagnostic reference",
        }
        prompt = self.control._prompt(task)
        contract = runner.json.loads(
            prompt.split("\n", 1)[1].split("\n\nEngineering procedure", 1)[0]
        )
        self.assertEqual(contract["task"]["goal"], original)
        self.assertEqual(contract["task"]["checks"], self.checks)
        self.assertEqual(
            contract["recovery_authorization"]["added_paths"], ["support.py"]
        )
        self.assertEqual(
            contract["recovery_authorization"]["authorization"],
            task["recovery"]["authorization"],
        )
        self.assertIn("only the listed added_paths", prompt)
        self.assertEqual(task["goal"], original)

    def test_validation_only_reruns_every_check_and_review_without_coding(self):
        legacy = self.directory / "attempts/one-1/legacy-check-result.json"
        runner.write_json(legacy, {"status": "passed", "uncertified": True})
        before = legacy.read_bytes()
        outcome = self.control._task(self.task)
        self.assertEqual(outcome, {"status": "succeeded", "task": "one"})
        self.assertEqual(
            self.calls, [("check", argv) for argv in self.checks] + [("native", True)]
        )
        self.assertEqual(legacy.read_bytes(), before)
        self.assertEqual(self.task["prior_result"], self.original_result)
        self.assertEqual(
            self.control.store.get_task(self.control.id, "one")["attempt"], 2
        )
        stages = self.directory / "attempts/one-2/stage-results"
        self.assertEqual(
            {path.stem for path in stages.iterdir()},
            {"coding", "checks", "review", "integration"},
        )
        coding = runner.read_json(stages / "coding.json")
        self.assertEqual(coding["outcome"]["status"], "not_requested")
        self.assertEqual(coding["outcome"]["reason"], "validation_only")
        for name in ("checks", "review"):
            record = runner.read_json(stages / (name + ".json"))
            self.assertEqual(record["outcome"]["status"], "passed")
            self.assertEqual(record["checks_digest"], runner.digest(self.checks))
            self.assertEqual(record["amendment_id"], "fixture-amendment")
            self.assertEqual(
                record["candidate_fingerprint"], self.seed["candidate_fingerprint"]
            )
        self.assertFalse((self.directory / "attempts/one-2/worker").exists())
        self.assertFalse(
            (self.source / "result.txt").exists(),
            "task success is not destination delivery",
        )

    def test_failed_original_check_does_not_request_review_or_coding_retry(self):
        self.failed_check = True
        outcome = self.control._task(self.task)
        self.assertEqual(outcome["status"], "blocked")
        self.assertEqual(self.calls, [("check", self.checks[0])])
        failed = self.control.store.get_task(self.control.id, "one")
        self.assertEqual(failed["attempt"], 2)
        failed["recovery"] = self.task["recovery"]
        self.assertFalse(self.control._can_retry(failed))
        self.assertEqual(failed["result"]["reason"], "check_failed")
        self.assertFalse(
            (self.directory / "attempts/one-2/stage-results/review.json").exists()
        )

    def test_recovery_check_or_candidate_binding_drift_stops_before_processes(self):
        for field, value in (
            ("checks_digest", "wrong"),
            ("from_attempt", 2),
            ("mode", "unknown"),
        ):
            with self.subTest(field=field):
                task = copy.deepcopy(self.task)
                task["recovery"][field] = value
                outcome = self.control._task(task)
                self.assertEqual(outcome["status"], "unknown")
                self.assertEqual(self.calls, [])
                self.assertFalse(
                    (self.directory / "attempts/one-2/stage-results").exists()
                )

    def test_retained_bytes_cannot_change_before_validation(self):
        (Path(self.seed["candidate_path"]) / "result.txt").write_text("changed\n")
        outcome = self.control._task(self.task)
        self.assertEqual(outcome["status"], "unknown")
        self.assertEqual(self.calls, [])
        self.assertFalse((self.directory / "attempts/one-2/stage-results").exists())
        self.assertEqual(
            (Path(self.seed["source_path"]) / "result.txt").read_text(), "retained\n"
        )

    def test_stage_result_refuses_overwrite_with_new_outcome(self):
        folder = self.directory / "stage-fixture"
        self.control._stage_result(
            folder, self.task, "checks", {"status": "passed"}, "original"
        )
        before = (folder / "stage-results/checks.json").read_bytes()
        with self.assertRaisesRegex(runner.RunnerError, "already exists"):
            self.control._stage_result(
                folder, self.task, "checks", {"status": "blocked"}, "original"
            )
        self.assertEqual((folder / "stage-results/checks.json").read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
