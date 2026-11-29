"""Real Git/current-generation retention; native termination is a named fixture."""
from pathlib import Path
import unittest
from unittest import mock

import test_workflow_current_revalidation as fixture_module
import workflow_current_retention as retention
import workflow_current_revalidation as current
import workflow_execution as engine
import workflow_protected_retention as protected
import workflow_revision_retirement as retirement
from workflow_state import read, write, WorkflowError


class CurrentRetentionTests(unittest.TestCase):
    def fixture(self, *, stopped):
        value = (fixture_module.StoppedCurrentContractTests() if stopped
                 else fixture_module.CurrentContractTests())
        self.addCleanup(value.doCleanups)
        value.setUp()
        if stopped:
            current.admit(value.run, value.f.session, value.candidate)
        else:
            value.test_fresh_plan_original_acceptance_and_truthful_resolution()
        return value

    def qualify(self, fixture, *, interrupted=False):
        run, execution = fixture.run, fixture.execution
        assignment = read(engine.assignment_path(run, execution, "WAVE-001", "TASK-001"))
        worker = Path(assignment["worktree"])
        history = {p: p.read_bytes() for directory in (
            run / "unresolved-queue", run / "repairs" / execution,
        ) for p in directory.rglob("*.json")}
        registry = run.parent.parent.parent / "workflow-capacity/reservations.json"
        capacity = registry.read_bytes() if registry.exists() else None
        with self.assertRaisesRegex(engine.ExecutionError, "unqualified worker"):
            retirement.verify_protected_cleanup(run, execution, [])
        if interrupted:
            original = protected.write

            def published(*args, **kwargs):
                original(*args, **kwargs)
                raise RuntimeError("fixture interruption after immutable retention publication")

            with mock.patch.object(protected, "write", side_effect=published), self.assertRaisesRegex(
                    RuntimeError, "after immutable retention publication"):
                retention.retain_workers(run, execution, session=fixture.f.session)
        rows = retention.retain_workers(run, execution, session=fixture.f.session)
        self.assertEqual(len(rows), 1)
        self.assertTrue(retirement.verify_protected_cleanup(run, execution, rows))
        self.assertEqual(retention.retain_workers(run, execution, verify_only=True), rows)
        self.assertEqual(retention.retain_workers(run, execution, session=fixture.f.session), rows)
        retirement.retire_sealed_revision_workers(run, execution, verify_only=True)
        self.assertTrue(worker.is_dir())
        self.assertTrue(engine.local_branch_exists(Path(assignment["git_root"]), assignment["branch"]))
        self.assertTrue(all(p.read_bytes() == raw for p, raw in history.items()))
        if capacity is not None:
            self.assertEqual(registry.read_bytes(), capacity)
        from workflow_reconcile import resource_inventory
        self.assertEqual([r for r in resource_inventory(run) if r.get("assignment_digest")
                          == assignment["assignment_digest"]], rows)
        path = run / "execution" / execution / "retired-workers" / assignment["assignment_digest"] / "retained.json"
        record = read(path)
        self.assertEqual(record["schema"], protected.CURRENT_SCHEMA)
        self.assertEqual(record["reason"], protected.CURRENT_REASON)
        self.assertNotIn("sealed_revision_sha256", record["binding"])
        self.assertFalse(any((path.parent / name).exists() for name in ("snapshot.json", "archived.json", "retired.json")))
        return assignment, path, rows

    def test_superseded_generation_retains_stopped_worker_and_rejects_live_or_tampered_replay(self):
        fixture = self.fixture(stopped=True)
        assignment, path, rows = self.qualify(fixture)
        # Keep the protected record through real fresh planning, worker acceptance,
        # correction and generation resolution. Old evidence remains historical.
        fixture_module.CurrentContractTests.test_fresh_plan_original_acceptance_and_truthful_resolution(fixture)
        self.assertEqual(retention.retain_workers(fixture.run, fixture.execution, verify_only=True), rows)
        self.assertTrue(retirement.verify_protected_cleanup(fixture.run, fixture.execution, rows))
        saved = path.read_bytes()
        state_path = engine.task_path(fixture.run, fixture.execution, "WAVE-001", "TASK-001")
        state = read(state_path)
        write(state_path, {**state, "status": "running"})
        try:
            with self.assertRaisesRegex(engine.ExecutionError, "superseded writer changed"):
                retirement.protected_disposition(fixture.run, assignment)
        finally:
            write(state_path, state)
        with mock.patch("workflow_resources.active_leases", return_value=[{
                "assignment_digest": assignment["assignment_digest"]}]), self.assertRaisesRegex(
                    WorkflowError, "runtime leases"):
            retirement.protected_disposition(fixture.run, assignment)
        record = read(path)
        write(path, {**record, "binding": {**record["binding"], "termination_sha256": "0" * 64}})
        try:
            with self.assertRaisesRegex(engine.ExecutionError, "evidence changed"):
                retirement.protected_disposition(fixture.run, assignment)
        finally:
            write(path, record)
        self.assertEqual(path.read_bytes(), saved)
        self.assertTrue(retirement.verify_protected_cleanup(fixture.run, fixture.execution, rows))
        candidate = Path(assignment["worktree"]) / "slice-001.py"
        candidate.write_text("VALUE = 7\n")
        with self.assertRaisesRegex(engine.ExecutionError, "frozen worker content changed"):
            retirement.protected_disposition(fixture.run, assignment)
        self.assertEqual(path.read_bytes(), saved)

    def test_failed_integrated_generation_retains_admitted_history_without_sealed_revision(self):
        fixture = self.fixture(stopped=False)
        assignment, path, rows = self.qualify(fixture, interrupted=True)
        wave_path = engine.wave_path(fixture.run, fixture.execution, "WAVE-001")
        wave = read(wave_path)
        self.assertEqual(wave["status"], "failed")
        self.assertFalse(any(k.endswith("_revision_id") for k in wave))
        saved = path.read_bytes()
        admission_path = fixture.run / "execution" / fixture.execution / "admissions/TASK-001.json"
        admission = read(admission_path)
        write(admission_path, {**admission, "termination_sha256": "0" * 64})
        try:
            with self.assertRaisesRegex(engine.ExecutionError, "historical native termination"):
                retirement.protected_disposition(fixture.run, assignment)
        finally:
            write(admission_path, admission)
        write(wave_path, {k: v for k, v in wave.items() if k != "failure_resolution"})
        try:
            with self.assertRaisesRegex(engine.ExecutionError, "corrective resolution"):
                retirement.protected_disposition(fixture.run, assignment)
        finally:
            write(wave_path, wave)
        self.assertEqual(path.read_bytes(), saved)
        self.assertTrue(retirement.verify_protected_cleanup(fixture.run, fixture.execution, rows))


if __name__ == "__main__":
    unittest.main()
