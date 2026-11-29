"""Two real slice deliveries; native identities/termination are fixture inputs."""
import hashlib
import json
from pathlib import Path
import unittest
from unittest import mock

import workflow_capacity as capacity
import workflow_composition as composition
import workflow_delivery as delivery
import workflow_delivery_admission as admission
import workflow_execution as engine
import workflow_factory as factory
import workflow_objectives as objectives
import workflow_program as program
import workflow_task_acceptance as acceptance
from test_workflow_execution import git
from test_workflow_fixture import complete_wave, prepare_execution
import test_workflow_spec_bootstrap as bootstrap
from workflow_state import WorkflowError, digest, read, write


class FactoryDeliveryTests(unittest.TestCase):
    def fixture(self):
        f = bootstrap.SdlcContractPreparationTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        git(f.repo, "switch", "-qc", "factory-fixture")
        f.objective["completion"] = {"boundary": "local-promoted", "live_operations": [],
                                     "allow_nonruntime_na": True}
        ids = ["AC-001", "AC-002", "AC-003"]
        body = (json.dumps([{"id": identity} for identity in ids]) + "\n").encode()
        phases = [{"id": "P1", "depends_on": [], "exit_criteria": ids}]
        manifest = {"schema": "maintain-project-specs/source-bundle-v2", "conflicts": [],
                    "planning": {"mode": "derived", "sources": ["docs/contracts/contract.json"],
                                 "rationale": "Two independent deliveries followed by their composition", "phases": phases},
                    "sources": [{"path": "docs/contracts/contract.json", "sha256": hashlib.sha256(body).hexdigest(),
                                 "authority": "normative", "role": "contract", "ids": ids,
                                 "references": [], "id_field": "id"}],
                    "coverage": [{"source_id": identity, "kind": "acceptance", "disposition": "required",
                                  "requirements": ["REQ-001"], "features": ["FEAT-001"],
                                  "reason": "Required independently verifiable behavior"} for identity in ids]}
        f.program = {"schema": "workflow/program-v2", "uat_criteria": [], "phases": phases,
                     "slices": [{"id": f"SLICE-{i:03d}", "phase": "P1",
                                 "depends_on": ["SLICE-001", "SLICE-002"] if i == 3 else [],
                                 "feature_ids": ["FEAT-001"], "requirement_ids": ["REQ-001"],
                                 "criteria": [identity], "regression_criteria": [], "change_kind": "non-runtime",
                                 "implementation_coverage": {identity: [f"core-{i}"]}}
                                for i, identity in enumerate(ids, 1)]}
        raw = json.dumps(manifest).encode()
        f.objective["inputs"] = {"manifest": "docs/contracts/manifest.json",
                                 "manifest_sha256": hashlib.sha256(raw).hexdigest(), "program_sha256": digest(f.program)}
        f.bundle_files = {"docs/contracts/manifest.json": raw, "docs/contracts/contract.json": body}
        accept = objectives.accept
        def select_outer(*args, **kwargs):
            result = accept(*args, **kwargs)
            f.project = Path(read(Path(result["run_dir"]) / "run.json")["project_root"])
            f.repo = Path(git(f.project, "rev-parse", "--show-toplevel"))
            return result
        with mock.patch.object(objectives, "accept", side_effect=select_outer):
            f.publish_and_plan()
        run = read(f.run_dir / "run.json")
        self.assertTrue(run["automatic_outer"])
        write(f.run_dir / "current-state.json", {"state_version": 2, "run_id": f.run_dir.name,
              "project_id": run["project_id"], "current_execution": None, "checkpoint_id": "checkpoint-0001",
              "current_phase": "sdlc-auto-steering", "status": "running", "needs_human": False})
        factory.activate(f.run_dir, expected_policy=capacity.digest(capacity.policy(f.run_dir)), session=f.session)
        f.plans = {}
        for i, name in enumerate(("a", "b", "c"), 1):
            execution = f"SLICE-{i:03d}"
            plan = f.run_dir / "plans" / (execution + ".plan.v1.md")
            plan.write_text(f.plan.read_text().replace("# FEAT-001", "# " + execution)
                            .replace("- Requirements: REQ-001", "- Requirements: REQ-001\n- Features: FEAT-001")
                            .replace("pair.py", name + ".txt").replace("code:pair", "code:" + name))
            plan.with_suffix(".md.lock").write_text("locked\n")
            check = {"id": f"core-{i}", "argv": ["{python}", "-I", "-c",
                     f"from pathlib import Path; assert Path('{name}.txt').read_text() == '{name}\\n'"],
                     "execution_policy": {"observation_interval_seconds": 30, "deadline": None}, "environment_keys": []}
            write(acceptance.policy_path(plan), {"schema": acceptance.SCHEMA, "tasks": {"TASK-001": {
                "requires": [], "criteria": [{"id": f"core-{i}", "purpose": "implementation", "disposition": "check",
                "reason": "Observe exact owned contents", "prerequisite": None, "resolution_stage": None,
                "check": {"kind": "command", "definition": check}}]}}})
            from workflow_validation import plan_path, SCHEMA
            write(plan_path(plan), {"schema": SCHEMA, "wave_checks": [{**check, "id": f"component-{i}"}], "final_checks": [check],
                                    "task_checks": {"TASK-001": [check]}})
            f.plans[execution] = plan
        return f

    def implement(self, f, execution, name):
        from workflow_worker_results import ingest_result
        assignment = engine.prepare_wave(f.run_dir, execution, "WAVE-001")[0]
        native = "synthetic-native-" + execution
        args = (f.run_dir, execution, "WAVE-001", "TASK-001")
        engine.arm_task(*args, assignment["assignment_digest"], next_session_sha256=objectives.session_hash(native))
        engine.start_task(*args, assignment["assignment_digest"], native, Path(assignment["scope_cwd"]))
        (Path(assignment["worktree"]) / (name + ".txt")).write_text(name + "\n")
        accepted = acceptance.produce(engine.assignment_path(*args), native)
        self.assertEqual(accepted["outcome"], "passed")
        termination = f.run_dir / "execution" / execution / "terminations/fixture.json"
        write(termination, {"schema": "workflow/worker-termination-v1", "assignment_digest": assignment["assignment_digest"],
                           "worker_session_hash": objectives.session_hash(native),
                           "observer_session_hash": objectives.session_hash(f.session), "status": "terminated",
                           "native_handle": native, "observation": "Synthetic fixture exit, not native qualification"})
        payload = {"task_id": "TASK-001", "assignment_digest": assignment["assignment_digest"], "status": "implemented",
                   "summary": "Scoped fixture implementation", "decisions": [], "open_risks": [], "spec_gaps": [],
                   "validation": "Actual frozen command passed", "review": "Exact one-file fixture review"}
        received = ingest_result(*args, payload, termination, f.session)
        engine.finish_task(*args, Path(received["receipt_path"]), "test: independent slice",
                           termination=termination, session_identity=f.session)
        engine.admit_task(*args, termination)
        self.assertEqual(engine.refill_wave(f.run_dir, execution, "WAVE-001"), [])
        engine.integrate_wave(f.run_dir, execution, "WAVE-001")
        complete_wave(f.run_dir, execution, "WAVE-001", "Actual combined checks", session=f.session)
        return engine.finalize_candidate(f.run_dir, execution, "Scoped fixture review", "test: finalize slice")

    def promote(self, f, execution):
        composition.prepare(f.run_dir, execution, expected_outer_head=engine.head(f.repo), session=f.session)
        proof = composition.validate(f.run_dir, execution, session=f.session)
        engine.seal_feature(f.run_dir, execution, "Actual composition passed", "test: seal slice")
        engine.promote_feature(f.run_dir, execution, "Actual aggregate checks passed")
        result = admission.admit(f.run_dir, execution)
        admitted = admission.verify_receipt(f.run_dir, result)
        self.assertTrue(all(check["id"].startswith("core-") for check in admitted["validation"]["checks"]))
        selected = composition._checks(f.run_dir, [execution])
        self.assertTrue(all(row["check"]["id"].startswith("core-") for row in selected))
        value = delivery.complete_local(f.run_dir, execution, result)
        self.assertEqual(delivery.verify_completion(f.run_dir, value), value)
        return proof, value

    def test_two_independent_deliveries_release_only_completed_dependencies(self):
        from workflow_phase import register
        f = self.fixture()
        for execution in ("SLICE-001", "SLICE-002"):
            prepare_execution(f.run_dir, f.project, execution, f.plans[execution], None, session=f.session)
            engine.seal_tdd_base(f.run_dir, execution, "test: frozen criteria")
        objective = objectives.validate_run(f.run_dir)[1]["revisions"][-1]["sha256"]
        def pending():
            before = (f.run_dir / "phase/index.json").read_bytes()
            with self.assertRaises(WorkflowError) as error:
                register(f.run_dir, "SLICE-003", objective_sha256=objective, session=f.session)
            self.assertEqual(error.exception.code, "DELIVERY_PENDING")
            self.assertEqual((f.run_dir / "phase/index.json").read_bytes(), before)
        pending()
        self.implement(f, "SLICE-001", "a")
        self.implement(f, "SLICE-002", "b")
        first, delivered = self.promote(f, "SLICE-001")
        pending()
        second, _ = self.promote(f, "SLICE-002")
        self.assertNotEqual(first["receipt"]["head"], second["receipt"]["head"])
        self.assertEqual(delivery.verify_completion(f.run_dir, delivered), delivered)
        self.assertEqual((f.repo / "a.txt").read_text(), "a\n")
        self.assertEqual((f.repo / "b.txt").read_text(), "b\n")
        register(f.run_dir, "SLICE-003", objective_sha256=objective, session=f.session)
        ready = program.slice_basis(f.run_dir, f.project, "SLICE-003")
        self.assertEqual(ready["slice"]["id"], "SLICE-003")
        prepare_execution(f.run_dir, f.project, "SLICE-003", f.plans["SLICE-003"], None, session=f.session)


if __name__ == "__main__":
    unittest.main()
