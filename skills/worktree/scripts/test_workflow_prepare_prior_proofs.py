"""Adjacent prior-wave proof consumption; synthetic owner gates, no live effects."""

import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import workflow_capacity as capacity
import workflow_execution as engine


class ReachedIntegration(Exception):
    """The unchanged next gate, before Git or allocation effects."""


class PriorWaveProofTests(unittest.TestCase):
    def exercise(self, prior, *, histories=None, active=None, task=None, review=None):
        calls = []
        ids = [f"WAVE-{index:03d}" for index in range(1, len(prior) + 2)]
        wave = {"wave_id": ids[-1], "status": "planned", "task_ids": ["TASK-001"]}
        records = {key: {"wave_id": key, "status": status}
                   for key, (status, _) in zip(ids[:-1], prior, strict=True)}
        records[ids[-1]] = wave
        satisfied = {key: result for key, (_, result) in zip(ids[:-1], prior, strict=True)}
        authority = {"classification": "IMPLEMENTATION_DEFECT", "blocker_key": "blocked",
                     "oracle": "oracle", "diagnosis_id": "diagnosis"}
        active = authority if active is None else active
        task = task or SimpleNamespace(diagnosis_id="diagnosis", regression_oracle="oracle")
        coordinator = {"selected_project_root": "/synthetic/project", "status": "waves_running",
                       "active_wave": None, "wave_ids": ids, "policy_sha256": engine.canonical_digest({}),
                       "integration_worktree": "/synthetic/integration", "plan_digest": "plan",
                       "validation_plan_sha256": "validation"}

        def outcome(value):
            if isinstance(value, BaseException):
                raise value
            return value

        def read(path):
            calls.append(("read", path.stem))
            return records.get(path.stem, {})

        def wave_proof(_run, _execution, _coordinator, key):
            calls.append(("wave", key))
            return outcome(satisfied[key])

        def failure_proof(_run, _execution, record, *, active=False):
            key = record["wave_id"]
            calls.append(("failure", key, active))
            return outcome(active_authority if active else (histories or {}).get(key, authority))

        def impact(message, *_args, **_kwargs):
            calls.append(("impact", message))
            if message == "plan repair review is invalid":
                return None, outcome(review)
            return {"requirements_sha256": "requirements", "design_sha256": "design"}, "receipt"

        def integration(_path):
            calls.append(("integration",))
            raise ReachedIntegration()

        def task_plan(_record):
            calls.append(("task",))
            return task

        active_authority = active
        patches = {"_factory_admission": mock.Mock(), "_prerequisite_work": mock.Mock(),
                   "_require_steering": mock.Mock(), "_impact": impact, "read_json": read,
                   "_wave_satisfied": wave_proof, "_validated_wave_failure": failure_proof,
                   "_task_plan_from_state": task_plan, "clean": integration,
                   "validate_run": mock.Mock(return_value=({}, {"revisions": [{"sha256": "objective"}]})),
                   "write_json_atomic": mock.Mock(side_effect=AssertionError("unexpected write")),
                   "_save_coordinator": mock.Mock(side_effect=AssertionError("unexpected write"))}
        with ExitStack() as stack:
            for name, value in patches.items():
                stack.enter_context(mock.patch.object(engine, name, value))
            stack.enter_context(mock.patch.object(capacity, "policy", return_value={}))
            try:
                engine._prepare_wave(Path("/synthetic/run"), "FEAT-001", ids[-1], coordinator)
            except BaseException as error:
                return SimpleNamespace(error=error, calls=calls, wave=wave)
        self.fail("preparation crossed the integration boundary")

    def assert_rejected(self, result, code, message):
        self.assertIsInstance(result.error, engine.ExecutionError)
        self.assertEqual(result.error.code, code)
        self.assertEqual(str(result.error), message)
        self.assertNotIn(("integration",), result.calls)
        self.assertNotIn("corrects", result.wave)

    def test_satisfied_failed_wave_is_verified_once(self):
        result = self.exercise([("failed", True), ("done", True), ("superseded", True)])
        self.assertIsInstance(result.error, ReachedIntegration)
        self.assertEqual([row for row in result.calls if row[0] == "wave"],
                         [("wave", "WAVE-001"), ("wave", "WAVE-002"), ("wave", "WAVE-003")])
        self.assertFalse(any(row[0] == "failure" for row in result.calls))

    def test_unresolved_history_once_each_retains_separate_active_check(self):
        result = self.exercise([("failed", False), ("failed", False)])
        self.assertIsInstance(result.error, ReachedIntegration)
        self.assertEqual([row for row in result.calls if row[0] == "failure"],
                         [("failure", "WAVE-002", True), ("failure", "WAVE-001", False),
                          ("failure", "WAVE-002", False)])
        self.assertEqual(result.wave["corrects"], ["WAVE-001", "WAVE-002"])
        self.assertEqual(result.wave["repair_authority"]["diagnosis_id"], "diagnosis")

    def test_incomplete_nonfailed_stops_before_later_wave(self):
        result = self.exercise([("planned", False), ("failed", True)])
        self.assert_rejected(result, "EXECUTION_STATE_INVALID", "prior wave is incomplete")
        self.assertNotIn(("wave", "WAVE-002"), result.calls)

    def test_wave_failure_and_cancellation_propagate_unchanged(self):
        for error in (ValueError("proof failed"), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__):
                result = self.exercise([("failed", error), ("done", True)])
                self.assertIs(result.error, error)
                self.assertNotIn(("wave", "WAVE-002"), result.calls)
                self.assertFalse(any(row[0] == "failure" for row in result.calls))

    def test_active_authority_failure_precedes_history(self):
        error = ValueError("active authority failed")
        result = self.exercise([("failed", False)], active=error)
        self.assertIs(result.error, error)
        self.assertEqual([row for row in result.calls if row[0] == "failure"],
                         [("failure", "WAVE-001", True)])

    def test_historical_authority_failure_stops_before_next_history(self):
        error = ValueError("historical authority failed")
        result = self.exercise([("failed", False), ("failed", False)], histories={"WAVE-001": error})
        self.assertIs(result.error, error)
        self.assertNotIn(("failure", "WAVE-002", False), result.calls)
        self.assertNotIn(("task",), result.calls)

    def test_blocker_mismatch_short_circuits_before_missing_oracle(self):
        result = self.exercise([("failed", False)], histories={"WAVE-001": {"blocker_key": "other"}})
        self.assert_rejected(result, "REPLAN_REQUIRED", "failed waves require separate repair ownership")
        self.assertNotIn(("task",), result.calls)

    def test_oracle_mismatch_rejects_before_next_history(self):
        result = self.exercise([("failed", False), ("failed", False)],
                               histories={"WAVE-001": {"blocker_key": "blocked", "oracle": "other"}})
        self.assert_rejected(result, "REPLAN_REQUIRED", "failed waves require separate repair ownership")
        self.assertNotIn(("failure", "WAVE-002", False), result.calls)

    def test_missing_authority_key_keeps_original_exception(self):
        result = self.exercise([("failed", False)], histories={"WAVE-001": {"blocker_key": "blocked"}})
        self.assertIsInstance(result.error, KeyError)
        self.assertEqual(result.error.args, ("oracle",))
        self.assertNotIn(("task",), result.calls)

    def test_corrective_task_mismatch_still_rejects(self):
        for task in (SimpleNamespace(diagnosis_id="other", regression_oracle="oracle"),
                     SimpleNamespace(diagnosis_id="diagnosis", regression_oracle="other")):
            with self.subTest(task=task):
                result = self.exercise([("failed", False)], task=task)
                self.assert_rejected(result, "REPLAN_REQUIRED", "unresolved wave requires its authorized corrective task")

    def test_plan_review_remains_before_historical_comparison(self):
        active = {"classification": "PLAN_DEFECT", "blocker_key": "blocked",
                  "oracle": "oracle", "diagnosis_id": "diagnosis"}
        review = {"replacement_validation_plan_sha256": "validation", "replacement_plan_sha256": "plan",
                  "requirements_sha256": "requirements", "design_sha256": "design", "objective_sha256": "objective"}
        result = self.exercise([("failed", False)], active=active, review=review)
        self.assertIsInstance(result.error, ReachedIntegration)
        self.assertLess(result.calls.index(("impact", "plan repair review is invalid")),
                        result.calls.index(("failure", "WAVE-001", False)))
        for key in review:
            with self.subTest(stale=key):
                result = self.exercise([("failed", False)], active=active, review={**review, key: "stale"})
                self.assert_rejected(result, "REPLAN_REQUIRED", "corrective dispatch does not use the reviewed plan")
                self.assertNotIn(("failure", "WAVE-001", False), result.calls)


if __name__ == "__main__":
    unittest.main()
