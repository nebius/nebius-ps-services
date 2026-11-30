"""Real Git and owner transitions; native identity and old helper identity are fixtures."""
import ast
import copy
import hashlib
from pathlib import Path
import sys
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_impact as impact
import workflow_phase as phase
import workflow_task_acceptance as acceptance
from workflow_state import WorkflowError, digest, read, write
from workflow_validation import plan_path
import test_workflow_contracts as contracts
from test_workflow_fixture import complete_wave, phase_checkpoint, seed_validation

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sdlc-classify-failure/scripts"))
import repair_control as repair
import repair_helper_continuation as helper
from test_repair_control import design_diagnosis, failure_payload


class HelperContinuationRealGitTests(unittest.TestCase):
    def ref(self, path):
        return {"reference": str(path.relative_to(self.f.run_dir)),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

    def checkpoint(self, current_phase, *, pointer=None):
        value = {"current_execution": "FEAT-001", "current_phase": current_phase,
                 "next_recommended_skill": current_phase,
                 "fingerprint_ids": [f"{key}:{value}" for key, value in sorted(self.fp.items())]}
        if pointer is not None:
            value["repair"] = pointer
        return phase_checkpoint(self.f.run_dir, value, session=self.f.session)

    def event(self, kind, component, **changes):
        value = failure_payload(proposed=kind, component=component,
            independent="Independent fixture owner failure after the retained completed operation.")
        value.update(integration_commit=self.head, fingerprints=self.fp, **changes)
        return repair.record_failure_event(self.f.run_dir, value)["event"]

    def dispatch(self, event, diagnosis=None):
        classified = repair.classify_failure(self.f.run_dir, "FEAT-001", event["event_id"],
            diagnosis["diagnosis_id"] if diagnosis else None)["classification"]
        attempted = repair.begin_remediation(self.f.run_dir, "FEAT-001", classified["classification_id"],
            "design" if diagnosis else "localized", "Correct the exact verified fixture boundary.",
            "evidence/fixture-cause.json")["attempt"]
        return classified, attempted

    def gate(self, surface, ordinal):
        path = self.f.run_dir / f"evidence/FEAT-001/gate-{ordinal}.json"
        write(path, {"schema": "agentic-sdlc/gate-evidence-v2", "execution_id": "FEAT-001", "surface": surface,
            "owner_skill": repair.REVALIDATION_ROUTES[surface], "status": "passed",
            "integration_commit": self.head, "fingerprints": self.fp,
            "evidence": ["Synthetic phase assessment; actual Git and acceptance are separate fixture proofs."]})
        return repair.record_revalidation(self.f.run_dir, {"schema": repair.REVALIDATION_EVIDENCE_SCHEMA,
            "execution_id": "FEAT-001", "surface": surface, "integration_commit": self.head,
            "fingerprints": self.fp, "evidence_reference": str(path.relative_to(self.f.run_dir)),
            "evidence_digest": "sha256:" + self.ref(path)["sha256"], "recorded_at": "2026-07-28T10:10:00Z"})

    def test_real_publication_settlement_prefix_completion_and_later_archive(self):
        f = self.f = contracts.DirectExecutionTests()
        f.workflow_owner = "agentic-sdlc"
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.addCleanup(f.tearDown)
        source = Path(phase.__file__).resolve()
        new_bytes = source.read_bytes()
        self.assertEqual(new_bytes.count(helper._NEW), 1)
        old_bytes = new_bytes.replace(helper._NEW, helper._OLD)
        original_identities = impact._identity_files

        def old_identities(*args, **kwargs):
            return {**original_identities(*args, **kwargs), str(source): hashlib.sha256(old_bytes).hexdigest()}

        # An exact old helper digest is the only simulated execution input.
        # All Git, criteria, acceptance, admission, basis and phase owners run.
        with mock.patch.object(impact, "_identity_files", side_effect=old_identities):
            f.plan.write_text(f.plan.read_text().split("### TASK-002")[0])
            checks = read(plan_path(f.plan))
            checks["task_checks"] = {"TASK-001": checks["task_checks"]["TASK-001"]}
            write(plan_path(f.plan), checks)
            seed_validation(f.plan)
            f.prepare()
            engine.seal_tdd_base(f.run_dir, "FEAT-001", "test: helper continuation base")
            assignment, = engine.prepare_wave(f.run_dir, "FEAT-001", "WAVE-001")
            _, native = f.result_start(assignment)
            f.result_write(assignment)
            accepted = acceptance.produce(engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"), native)
            self.assertEqual(accepted["outcome"], "passed")
            received, termination, _ = f.result_ingest(assignment)
            f.result_finish(assignment, received, termination)
            engine.admit_task(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", termination)
            engine.integrate_wave(f.run_dir, "FEAT-001", "WAVE-001")
            complete_wave(f.run_dir, "FEAT-001", "WAVE-001", "Original fixture check", session=f.session)
            coordinator = engine._load_coordinator(f.run_dir, "FEAT-001")
            self.head = coordinator["integration_head"]
            old_pointer = read(impact._basis_path(f.run_dir, "FEAT-001"))
            project = Path(coordinator["integration_worktree"]) / coordinator["project_scope"]
            self.fp = {name: "sha256:" + hashlib.sha256((project / f"docs/{name}.md").read_bytes()).hexdigest()
                       for name in ("requirements", "design")}
            self.fp.update(plan="sha256:" + coordinator["plan_digest"], basis="sha256:" + old_pointer["sha256"])
            self.checkpoint("sdlc-create-design")
            event = self.event("DESIGN_DEFECT", "original-design")
            diagnosis = repair.record_diagnosis(f.run_dir, design_diagnosis(event))["diagnosis"]
            classification, attempt = self.dispatch(event, diagnosis)
            cursor = repair.complete_remediation(f.run_dir, "FEAT-001", attempt["dispatch_id"], "succeeded",
                "evidence/design-verified.json")["control"]["revalidation"]
            self.assertEqual(len(cursor["required"]), 9)
            for index, row in enumerate(cursor["required"][:-2]):
                self.gate(row["surface"], index)
            prior = self.checkpoint("sdlc-update-documents")
            cursor = repair._load_control(f.run_dir, "FEAT-001")["revalidation"]
            proposed = {**prior, "checkpoint_id": f"checkpoint-{int(prior['checkpoint_id'].split('-')[1]) + 1:04d}",
                        "current_phase": "align", "next_recommended_skill": "align"}
            # Execute the original bounded validator source without editing any catalog.
            node = next(node for node in ast.parse(old_bytes).body if isinstance(node, ast.FunctionDef) and node.name == "_validate_state")
            namespace = dict(vars(phase))
            exec(compile(ast.Module(body=[node], type_ignores=[]), "old-phase-fixture.py", "exec"), namespace)
            with mock.patch.object(phase, "_validate_state", namespace["_validate_state"]), self.assertRaises(WorkflowError):
                phase.publish(f.run_dir, "FEAT-001", proposed, self.fp, expected_sha256=digest(prior), session=f.session)
            self.assertEqual(phase.current(f.run_dir, "FEAT-001"), prior)
            failure_path = f.run_dir / "evidence/FEAT-001/phase-denial.json"
            write(failure_path, {"execution_id": "FEAT-001", "status": "failed", "exit_code": 1,
                "operation": "workflow_phase.publish fixture", "observed": "PHASE_STATE_INVALID: original validator rejected align",
                "cursor": cursor, "failing_input_fields": {key: proposed[key] for key in
                    ("checkpoint_id", "current_phase", "next_recommended_skill")},
                "predecessor_checkpoint": prior["checkpoint_id"], "predecessor_sha256": digest(prior),
                "source_path": str(source), "source_sha256": hashlib.sha256(old_bytes).hexdigest()})
            event = self.event("VALIDATION_DEFECT", "phase-token", operation="workflow_phase.publish",
                               evidence_digests={"failure": "sha256:" + self.ref(failure_path)["sha256"]})
            classification, attempt = self.dispatch(event)
            pointer = {"schema": "agentic-sdlc/repair-state-pointer-v1", "control": "repairs/FEAT-001/repair-control.json",
                "failure_event": f"repairs/FEAT-001/events/{event['event_id']}.json",
                "classification": f"repairs/FEAT-001/classifications/{classification['classification_id']}.json", "diagnosis": None}
            self.checkpoint("sdlc-validate-codes", pointer=pointer)
        original_task = engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001").read_bytes()
        impact.settle_execution(f.run_dir, "FEAT-001", coordinator["plan_digest"], Path(coordinator["selected_project_root"]))
        new_pointer = read(impact._basis_path(f.run_dir, "FEAT-001"))
        self.fp["basis"] = "sha256:" + new_pointer["sha256"]
        predecessor = self.checkpoint("sdlc-validate-codes", pointer=pointer)
        published = self.checkpoint("align", pointer=pointer)
        selected = phase.root(f.run_dir, "FEAT-001")
        publication = selected / "publications" / (read(selected / "publication.json")["sha256"] + ".json")
        archive = repair._repair_root(f.run_dir, "FEAT-001") / "cursor-archives" / (
            repair._digest({"action": "record-failure", "event_id": event["event_id"]}) + ".json")
        old_copy, new_copy = f.run_dir / "context/old-phase.py", f.run_dir / "context/new-phase.py"
        for path, content in ((old_copy, old_bytes), (new_copy, new_bytes)):
            path.write_bytes(content)
            path.chmod(0o600)
        row = {"path": str(source), "before": hashlib.sha256(old_bytes).hexdigest(),
               "after": hashlib.sha256(new_bytes).hexdigest(), "before_source": self.ref(old_copy), "after_source": self.ref(new_copy)}
        reviewed = f.run_dir / "context/source-review.json"
        write(reviewed, {"schema": helper.SOURCE_REVIEW, "scope": helper.RULE, "status": "reviewed",
            "reviewed_rows": [{key: row[key] for key in ("path", "before", "after")} | {"contract": "phase-token-admission"}]})
        review_path = f.run_dir / "context/helper-review.json"
        write(review_path, {"schema": helper.REVIEW, "execution_id": "FEAT-001", "rule": helper.RULE,
            "dispatch_id": attempt["dispatch_id"], "archive": self.ref(archive),
            "old_basis": self.ref(f.run_dir / old_pointer["path"]), "new_basis": self.ref(f.run_dir / new_pointer["path"]),
            "failure": self.ref(failure_path), "publication": self.ref(publication),
            "predecessor": self.ref(selected / "checkpoints" / (predecessor["checkpoint_id"] + ".json")),
            "helper_delta": [row], "source_review": self.ref(reviewed)})
        with mock.patch("workflow_transition.runtime_session_identity", return_value=f.session):
            ref = repair.prepare_helper_continuation(f.run_dir, "FEAT-001", attempt["dispatch_id"], self.ref(review_path))
        control_before = repair._control_path(f.run_dir, "FEAT-001").read_bytes()
        with mock.patch("workflow_transition.runtime_session_identity", return_value=f.session):
            self.assertEqual(repair.prepare_helper_continuation(f.run_dir, "FEAT-001", attempt["dispatch_id"], self.ref(review_path)), ref)
        self.assertEqual(repair._control_path(f.run_dir, "FEAT-001").read_bytes(), control_before)
        result = repair.complete_remediation(f.run_dir, "FEAT-001", attempt["dispatch_id"], "succeeded",
            "evidence/phase-publication.json", helper_continuation=ref)
        self.assertEqual(result["control"]["revalidation"]["cursor"], 7)
        self.assertEqual(result["control"]["revalidation"]["completed_revalidation_ids"], [])
        self.assertEqual(phase.current(f.run_dir, "FEAT-001"), published)
        self.gate("alignment", 7)
        carried = copy.deepcopy(repair._load_control(f.run_dir, "FEAT-001")["revalidation"])
        self.event("VALIDATION_DEFECT", "later-independent-validator")
        archives = [read(path) for path in archive.parent.glob("*.json")]
        self.assertTrue(any(value["previous"] == carried for value in archives))
        self.assertEqual(engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001").read_bytes(), original_task)
        self.assertEqual(repair._helper_continuation_call("verify", f.run_dir, "FEAT-001", ref)["retained_prefix"],
                         carried["retained_prefix"])


if __name__ == "__main__":
    unittest.main()
