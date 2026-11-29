"""Actual task acceptance through aggregate promotion; native exit is synthetic."""
from pathlib import Path
import unittest

import workflow_composition as composition
import workflow_execution as engine
import workflow_task_acceptance as acceptance
from workflow_state import read


class FactoryLifecycleTests(unittest.TestCase):
    def test_tasks_finish_integrate_compose_and_promote_without_authority_stubs(self):
        from test_workflow_factory_candidates import CandidateAdmissionTests
        from test_workflow_fixture import complete_wave
        fixture = CandidateAdmissionTests.fixture(self)
        run = fixture.run_dir
        assignments = engine.prepare_wave(run, "FEAT-001", "WAVE-001")
        while assignments:
            for assignment in assignments:
                _, native = fixture.result_start(assignment)
                fixture.result_write(assignment)
                output = acceptance.produce(engine.assignment_path(run, "FEAT-001", "WAVE-001", assignment["task_id"]), native)
                self.assertEqual(output["outcome"], "passed")
                receipt, observation, _ = fixture.result_ingest(assignment)
                fixture.result_finish(assignment, receipt, observation)
                engine.admit_task(run, "FEAT-001", "WAVE-001", assignment["task_id"], observation)
            assignments = engine.refill_wave(run, "FEAT-001", "WAVE-001")
        engine.integrate_wave(run, "FEAT-001", "WAVE-001")
        complete_wave(run, "FEAT-001", "WAVE-001", "Actual fixture combined checks", session=fixture.session)
        sealed = engine.finalize_candidate(run, "FEAT-001", "Fixture scoped review", "test: final factory candidate")
        original_head = sealed["integration_head"]
        base = engine.head(Path(sealed["project_root"]))
        composition.prepare(run, "FEAT-001", expected_outer_head=base, session=fixture.session)
        proof = composition.validate(run, "FEAT-001", session=fixture.session)
        engine.seal_feature(run, "FEAT-001", "Actual aggregate PASS", "test: seal factory")
        result = engine.promote_feature(run, "FEAT-001", "Exact composed fixture verified")
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["integration_head"], original_head)
        self.assertEqual(result["promoted_head"], proof["receipt"]["head"])
        self.assertNotEqual(result["promoted_head"], original_head)
        self.assertEqual(engine.head(Path(result["project_root"])), proof["receipt"]["head"])
        self.assertFalse(Path(result["integration_worktree"]).exists())
        self.assertEqual(read(run / "execution/FEAT-001/coordinator.json")["composition"], proof["reference"])


if __name__ == "__main__":
    unittest.main()
