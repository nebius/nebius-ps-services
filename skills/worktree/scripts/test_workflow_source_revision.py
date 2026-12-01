"""Real-Git source correction and replay; native identities are explicit fixtures."""

from test_workflow_fixture import phase_checkpoint

import copy
import hashlib
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

import test_workflow_spec_bootstrap as bootstrap
import workflow_execution as engine
import workflow_revision as revision
import workflow_source_revision as source
from test_workflow_execution import git
from test_workflow_fixture import prepare_execution
from workflow_objectives import session_hash, validate_run
from workflow_publication import _basis
from workflow_state import WorkflowError, digest, read, write


class SourceFixture(unittest.TestCase):
    obligation_count = 3
    coverage_reason = "required behavior"
    manifest_name = "docs/contracts/manifest.json"

    def extra_bundle_files(self):
        return {}

    def setUp(self):
        self.fixture = bootstrap.SdlcContractPreparationTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        f = self.fixture
        self.session = f.session
        ids = [f"AC-{index:03d}" for index in range(1, self.obligation_count + 1)]
        body = (json.dumps([{"id": identity, **({"status": "unspecified"} if index == 0 else {})}
                            for index, identity in enumerate(ids)]) + "\n").encode()
        phases = [{"id": "P1", "depends_on": [], "exit_criteria": ids}]
        self.manifest = {
            "schema": "maintain-project-specs/source-bundle-v2", "conflicts": [],
            "planning": {"mode": "derived", "sources": ["docs/contracts/contract.json"],
                         "rationale": "One contract needs one milestone", "phases": phases},
            "sources": [{"path": "docs/contracts/contract.json", "sha256": hashlib.sha256(body).hexdigest(),
                         "authority": "normative", "role": "contract", "ids": ids,
                         "references": [], "id_field": "id"}],
            "coverage": [{"source_id": identity, "kind": "acceptance", "disposition": "required",
                          "requirements": ["REQ-001"], "features": ["FEAT-001"], "reason": self.coverage_reason} for identity in ids],
        }
        f.program = {"schema": "workflow/program-v2", "uat_criteria": [], "phases": phases,
                     "slices": [{"id": "SLICE-001", "phase": "P1", "depends_on": [],
                                 "feature_ids": ["FEAT-001"], "requirement_ids": ["REQ-001"],
                                 "criteria": ids, "regression_criteria": [], "change_kind": "non-runtime",
                                 "implementation_coverage": {identity: ["fixture-readme"] for identity in ids}}]}
        extra_files = self.extra_bundle_files()
        raw = json.dumps(self.manifest).encode()
        f.objective["inputs"] = {"manifest": self.manifest_name, "manifest_sha256": hashlib.sha256(raw).hexdigest(),
                                 "program_sha256": digest(f.program)}
        f.bundle_files = {self.manifest_name: raw, "docs/contracts/contract.json": body, **extra_files}
        f.publish_and_plan()
        f.plan.write_text(f.plan.read_text().replace("# FEAT-001", "# SLICE-001")
                          .replace("- Requirements: REQ-001", "- Requirements: REQ-001\n- Features: FEAT-001"))
        from workflow_task_acceptance import SCHEMA, policy_path
        check = {"kind": "command", "definition": {"id": "pair-check", "argv": ["{python}", "-I", "-c",
                 "from pathlib import Path; assert Path('pair.py').read_text() == 'VALUE = 1\\n'"],
                 "execution_policy": {"observation_interval_seconds": 30, "deadline": None}, "environment_keys": []}}
        write(policy_path(f.plan), {"schema": SCHEMA, "tasks": {"TASK-001": {"requires": [], "criteria": [{
            "id": "core-check", "purpose": "implementation", "disposition": "check", "reason": "Observe candidate value",
            "prerequisite": None, "resolution_stage": None, "check": check}]}}})
        self.run = f.run_dir
        coordinator = prepare_execution(self.run, f.project, "SLICE-001", f.plan, None, session=self.session)
        self.integration = Path(coordinator["integration_worktree"])
        self.parent = engine.seal_tdd_base(self.run, "SLICE-001", "test: source revision base")["integration_head"]
        self.assignment = engine.prepare_wave(self.run, "SLICE-001", "WAVE-001")[0]
        self.start(self.assignment)
        (Path(self.assignment["worktree"]) / "pair.py").write_text("VALUE = 1\n")
        self.blocked, self.termination = self.intake(self.assignment, "blocked")
        self.basis = _basis(self.run, "SLICE-001")
        self.old_objective = validate_run(self.run)[1]["revisions"][-1]
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sdlc-classify-failure/scripts"))
        import repair_control
        self.repair = repair_control
        self.checkpoint()
        self.env_event, self.env_classification, self.env_dispatch = self.classify("ENVIRONMENT_DEFECT", "environment")
        self.event, self.classification, self.dispatch = self.classify("SPEC_GAP", "source")
        self.declaration_path = self.run / "context/source-declaration.json"
        write(self.declaration_path, {"schema": source.DECLARATION, "files": ["docs/contracts/contract.json"],
                                      "next_manifest": "docs/contracts/manifest.v2.json", "reason": "Specify the omitted status"})

    def start(self, assignment):
        args = (self.run, assignment["execution_id"], assignment["wave_id"], assignment["task_id"])
        engine.arm_task(*args, assignment["assignment_digest"])
        native = "source-fixture-" + assignment["task_id"]
        engine.start_task(*args, assignment["assignment_digest"], native, Path(assignment["scope_cwd"]))
        return native

    def intake(self, assignment, status):
        from workflow_worker_results import ingest_result
        state = read(engine.task_path(self.run, "SLICE-001", assignment["wave_id"], assignment["task_id"]))
        path = self.run / "execution/SLICE-001/terminations" / (assignment["task_id"] + ".json")
        write(path, {"schema": "workflow/worker-termination-v1", "assignment_digest": assignment["assignment_digest"],
                     "worker_session_hash": state["worker_session_hash"], "observer_session_hash": session_hash(self.session),
                     "status": "terminated", "native_handle": "synthetic-source-fixture", "observation": "Synthetic exit, not native proof"})
        payload = {"task_id": assignment["task_id"], "assignment_digest": assignment["assignment_digest"],
                   "status": status, "summary": "Fixture candidate", "decisions": [], "open_risks": [], "spec_gaps": [],
                   "validation": "Fixture validation", "review": "Fixture review"}
        value = ingest_result(self.run, "SLICE-001", assignment["wave_id"], assignment["task_id"], payload, path, self.session)
        return read(Path(value["receipt_path"])), path

    def checkpoint(self):
        coordinator = engine._load_coordinator(self.run, "SLICE-001")
        before = revision._specs(coordinator)[1]
        checkpoint = {"run_id": self.run.name, "project_id": read(self.run / "run.json")["project_id"],
                      "current_execution": "SLICE-001", "checkpoint_id": "checkpoint-0099",
                      "current_phase": "sdlc-implement-plan", "status": "running", "fingerprint_ids": [
                          *[key + ":sha256:" + value for key, value in before.items()],
                          "plan:sha256:" + coordinator["plan_digest"], "basis:sha256:" + self.basis]}
        phase_checkpoint(self.run, checkpoint)
        write(self.run / "checkpoints/checkpoint-0099.json", checkpoint)
        write(self.run / "checkpoints/latest.json", {"checkpoint_id": "checkpoint-0099", "path": "checkpoints/checkpoint-0099.json"})

    def classify(self, kind, component):
        from test_repair_control import failure_payload, localized_diagnosis
        payload = failure_payload(proposed=kind, component=component, independent="evidence/independent-cause.json")
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            payload.pop(key)
        with mock.patch("workflow_transition.runtime_session_identity", return_value=self.session):
            event = self.repair.capture_worker_failure(self.run, "SLICE-001", "WAVE-001", "TASK-001",
                                                       self.blocked["receipt_sha256"], payload)["event"]
            diagnosis = localized_diagnosis(event)
            diagnosis.update(execution_id="SLICE-001", result="spec_gap" if kind == "SPEC_GAP" else "environment_defect")
            diagnosis = self.repair.record_diagnosis(self.run, diagnosis)["diagnosis"]
            classification = self.repair.classify_failure(self.run, "SLICE-001", event["event_id"], diagnosis["diagnosis_id"])["classification"]
            dispatch = self.repair.begin_remediation(self.run, "SLICE-001", classification["classification_id"], "localized",
                                                     "Correct only the proven causal owner.", "evidence/causal-proof.json")["attempt"]
        return event, classification, dispatch

    def prepare(self):
        return revision.prepare_source_revision(self.run, "SLICE-001", self.classification["classification_id"],
                                                self.dispatch["dispatch_id"], [self.termination], self.declaration_path, self.session)

    def author(self, prepared):
        from project_specs_lib.transaction import publish_spec_pair
        path = self.integration / "docs/contracts/contract.json"
        path.write_bytes(path.read_bytes().replace(b"unspecified", b"conflict"))
        manifest = copy.deepcopy(self.manifest)
        manifest["sources"][0]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        (self.integration / "docs/contracts/manifest.v2.json").write_text(json.dumps(manifest))
        requirements = (self.integration / "docs/requirements.md").read_bytes()
        design = (self.integration / "docs/design.md").read_bytes().replace(
            b"#### Design Details\n", b"#### Design Details\n\nThe admitted contract specifies the conflict status.\n")
        publish_spec_pair(self.integration, requirements_candidate=requirements, design_candidate=design,
                          expected_git_head=self.parent, expected_requirements_sha256=prepared["before"]["requirements"],
                          expected_design_sha256=prepared["before"]["design"], operation_id="source-fixture",
                          expected_objective_sha256=self.old_objective["sha256"], expected_basis_sha256=self.basis)
        before = {**prepared["source"]["source"]["files"],
                  **{"docs/" + k + ".md": {"sha256": v, "mode": "100644"} for k, v in prepared["before"].items()},
                  "docs/contracts/manifest.v2.json": None}
        self.review_path = self.run / "context/source-review.json"
        write(self.review_path, {"schema": source.REVIEW, "execution_id": "SLICE-001", "revision_id": self.dispatch["dispatch_id"],
                                "prepare_sha256": prepared["sha256"], "publication_id": "source-fixture",
                                "files": {name: {"before": value, "after": source.file_record(self.integration, name)} for name, value in before.items()},
                                "reviews": {key: "Reviewed exact conflict status and retained identifiers." for key in (
                                    "contract_consistency", "security", "coverage")}})

    def seal(self):
        return source.seal_source_revision(self.run, "SLICE-001", self.dispatch["dispatch_id"],
                                           "source-fixture", self.review_path, "fix: source contract status", self.session)


class SourceRevisionTests(SourceFixture):
    def replacement(self):
        import workflow_impact as impact
        from project_specs_lib.impact import statement_inventory
        from test_workflow_fixture import replan_future
        from workflow_refinement import refinement, settle
        from workflow_task_acceptance import policy_path
        value = refinement(self.run)
        claim = {key: value[key] for key in ("objective_id", "revision", "intent_sha256")}
        claim.update(schema=impact.CLAIM_SCHEMA, declared_effects=["design", "requirements"],
                     declared_plan_action="replan_required", dispositions=[{
                         "statement": item["key"], "disposition": "changed_contract", "requirements": ["REQ-001"],
                         "design": ["FEAT-001"], "effects": ["design", "requirements"], "reason": None,
                     } for item in statement_inventory(value["extracted"])])
        settle(self.run, claim, execution_id="SLICE-001")
        original = self.fixture.plan.read_text()
        plan = self.fixture.plan.with_name("SLICE-001.plan.v2.md")
        plan.write_text(original.replace("Plan v1", "Plan v2") + "\n### TASK-002" +
                        original.split("### TASK-001", 1)[1])
        plan.with_suffix(".md.lock").write_text("locked\n")
        policy = read(policy_path(self.fixture.plan))
        replacement = copy.deepcopy(policy["tasks"]["TASK-001"])
        replacement["criteria"][0]["id"] = "replacement-check"
        policy["tasks"]["TASK-002"] = replacement
        write(policy_path(plan), policy)
        replan_future(self.run, "SLICE-001", plan, None, session=self.session)
        return engine.prepare_wave(self.run, "SLICE-001", "WAVE-002")[0]

    def test_prepare_seal_replay_preserves_old_evidence_and_advances_whole_source_basis(self):
        from workflow_source_obligations import (
            carried_verification_required,
            observe_source_invalidation_continuation,
        )
        original = (Path(self.assignment["worktree"]) / "pair.py").read_bytes()
        prepared = self.prepare()
        self.assertEqual(self.prepare(), prepared)
        self.author(prepared)
        self.assertEqual(revision.observe_pending_revision(self.run, "SLICE-001"), prepared)
        sealed = self.seal()
        self.assertEqual(self.seal(), sealed)
        self.assertEqual(len(validate_run(self.run)[1]["revisions"]), 2)
        self.assertEqual(sealed["replacement"]["affected_obligations"], ["AC-001", "AC-002", "AC-003"])
        self.assertEqual((Path(self.assignment["worktree"]) / "pair.py").read_bytes(), original)
        self.assertTrue((self.integration / "docs/contracts/manifest.json").exists())
        self.assertTrue(carried_verification_required(self.run, "SLICE-001", self.env_dispatch["dispatch_id"]))
        proof = observe_source_invalidation_continuation(self.run, "SLICE-001", self.env_dispatch["dispatch_id"])
        self.assertIn("design", {row["surface"] for row in proof["invalidations"]})

    def test_exact_source_declaration_and_review_deny_unrelated_changes(self):
        prepared = self.prepare()
        self.author(prepared)
        (self.integration / "pair.py").write_text("unrelated\n")
        with self.assertRaises(engine.ExecutionError):
            self.seal()
        self.assertEqual(git(self.integration, "rev-parse", "HEAD"), self.parent)

    def test_seal_recovers_commit_before_objective_publication(self):
        prepared = self.prepare()
        self.author(prepared)
        original = revision._git
        def interrupt(project, *arguments):
            value = original(project, *arguments)
            if arguments[0] == "commit":
                raise RuntimeError("after actual source commit")
            return value
        with mock.patch.object(revision, "_git", side_effect=interrupt), self.assertRaisesRegex(RuntimeError, "after actual"):
            self.seal()
        head = git(self.integration, "rev-parse", "HEAD")
        self.assertNotEqual(head, self.parent)
        self.assertEqual(validate_run(self.run)[1]["revisions"][-1], self.old_objective)
        sealed = self.seal()
        self.assertEqual(sealed["head"], head)
        self.assertEqual(len(validate_run(self.run)[1]["revisions"]), 2)

    def test_seal_recovers_objective_before_carry_and_final_seal(self):
        import workflow_objectives
        prepared = self.prepare()
        self.author(prepared)
        original = workflow_objectives._revision
        def interrupt(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError("after actual objective revision")
        with mock.patch.object(workflow_objectives, "_revision", side_effect=interrupt), self.assertRaisesRegex(RuntimeError, "after actual objective"):
            self.seal()
        self.assertEqual(len(validate_run(self.run)[1]["revisions"]), 2)
        head = git(self.integration, "rev-parse", "HEAD")
        sealed = self.seal()
        self.assertEqual(self.seal(), sealed)
        self.assertEqual(sealed["head"], head)
        self.assertEqual(len(validate_run(self.run)[1]["revisions"]), 2)

    def test_source_rejects_foreign_owner_candidate_drift_and_old_manifest_mutation(self):
        from workflow_state import WorkflowError
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            revision.prepare_source_revision(self.run, "SLICE-001", self.classification["classification_id"],
                self.dispatch["dispatch_id"], [self.termination], self.declaration_path, "foreign-coordinator")
        prepared = self.prepare()
        self.author(prepared)
        candidate = Path(self.assignment["worktree"]) / "pair.py"
        original = candidate.read_bytes()
        candidate.write_bytes(original + b"# drift\n")
        with self.assertRaises(engine.ExecutionError):
            self.seal()
        candidate.write_bytes(original)
        old_manifest = self.integration / "docs/contracts/manifest.json"
        old_manifest.write_bytes(old_manifest.read_bytes() + b"\n")
        with self.assertRaises(engine.ExecutionError):
            self.seal()
        self.assertEqual(git(self.integration, "rev-parse", "HEAD"), self.parent)

    def test_deleted_carry_cannot_become_generic_completion(self):
        from workflow_source_obligations import carried_verification_required
        prepared = self.prepare()
        self.author(prepared)
        self.seal()
        path = revision._directory(self.run, "SLICE-001", self.dispatch["dispatch_id"], "source") / "carry.json"
        path.unlink()
        with self.assertRaises((OSError, engine.ExecutionError)):
            carried_verification_required(self.run, "SLICE-001", self.env_dispatch["dispatch_id"])

    def test_affected_delivered_obligation_is_rejected_before_source_commit(self):
        prepared = self.prepare()
        self.author(prepared)
        completion = {"fixture": "verified external delivery owner seam"}
        write(self.run / "delivery/SLICE-000/completion.json", completion)
        reference = {"receipt": "fixture-admission", "sha256": "a" * 64}
        with mock.patch("workflow_delivery.verify_completion", return_value=completion), \
                mock.patch("workflow_delivery.completion_admission", return_value=reference), \
                mock.patch("workflow_delivery_admission.verify_receipt", return_value={"criteria": ["AC-002"]}) as verify:
            with self.assertRaisesRegex(engine.ExecutionError, "already-delivered"):
                self.seal()
            verify.assert_called_once_with(self.run, reference, current=False)
        self.assertEqual(git(self.integration, "rev-parse", "HEAD"), self.parent)
        self.assertEqual(validate_run(self.run)[1]["revisions"][-1], self.old_objective)

    def test_reviewed_helper_delta_survives_source_authoring_without_old_basis_recompute(self):
        import workflow_impact as impact
        import workflow_support_revision as support
        old = read(self.run / "bases/SLICE-001" / (self.basis + ".json"))
        identities = copy.deepcopy(old["identities"])
        changed = str(Path(source.__file__).resolve())
        identities[changed] = "f" * 64
        coordinator = engine._load_coordinator(self.run, "SLICE-001")
        path = self.run / "context/source-helper-review.json"
        write(path, {"schema": support.REVIEW, "old_basis_sha256": self.basis,
                     "old_assignment_digest": self.assignment["assignment_digest"],
                     "worker_result_receipt_sha256": self.blocked["receipt_sha256"],
                     "candidate_sha256": digest(support._candidate(coordinator, self.assignment)),
                     "files": {changed: {"before": old["identities"][changed], "after": "f" * 64}},
                     "code_review": "passed", "security_review": "passed",
                     "checks": [{"command": "Synthetic frozen helper delta", "outcome": "passed"}]})
        with mock.patch.object(impact, "_identity_files", return_value=identities):
            eligibility = source.source_revision_eligibility(self.run, "SLICE-001", self.assignment,
                self.blocked["receipt_sha256"], self.declaration_path, self.session, helper_review=path)
            self.assertEqual(eligibility["source"]["objective"], self.old_objective)
            prepared = revision.prepare_source_revision(self.run, "SLICE-001", self.classification["classification_id"],
                self.dispatch["dispatch_id"], [self.termination], self.declaration_path, self.session, helper_review=path)
            self.author(prepared)
            with mock.patch("workflow_validation_revision.verify_helper_adoption", side_effect=AssertionError("old mutable basis reader")):
                self.assertEqual(revision.observe_pending_revision(self.run, "SLICE-001"), prepared)
                self.assertEqual(self.seal()["objective"]["revision"], "r0002")

    def test_declaration_scope_and_manifest_membership_fail_before_effects(self):
        from project_specs_lib.contracts import ProjectSpecError
        original = read(self.declaration_path)
        coordinator = read(engine.coordinator_path(self.run, "SLICE-001"))
        for changes in ({"files": ["pair.py"]}, {"files": ["docs/requirements.md"]},
                        {"files": ["../contract.json"]}, {"next_manifest": "docs/contracts/manifest.json"}):
            with self.subTest(changes=changes):
                write(self.declaration_path, {**original, **changes})
                with self.assertRaises((engine.ExecutionError, ProjectSpecError, ValueError)):
                    self.prepare()
                self.assertEqual(read(engine.coordinator_path(self.run, "SLICE-001")), coordinator)
        write(self.declaration_path, original)
        prepared = self.prepare()
        self.author(prepared)
        manifest = self.integration / "docs/contracts/manifest.v2.json"
        value = json.loads(manifest.read_bytes())
        value["coverage"][0]["reason"] = "Different source interpretation"
        manifest.write_text(json.dumps(value))
        with self.assertRaises(engine.ExecutionError):
            self.seal()
        self.assertEqual(git(self.integration, "rev-parse", "HEAD"), self.parent)

    def test_staged_executable_mode_cannot_escape_review_with_filemode_disabled(self):
        prepared = self.prepare()
        self.author(prepared)
        git(self.integration, "config", "core.filemode", "false")
        name = "docs/contracts/contract.json"
        git(self.integration, "add", name)
        git(self.integration, "update-index", "--chmod=+x", name)
        self.assertEqual(source.file_record(self.integration, name)["mode"], "100644")
        with self.assertRaisesRegex(engine.ExecutionError, "mode"):
            self.seal()
        self.assertEqual(git(self.integration, "rev-parse", "HEAD"), self.parent)

    def test_hidden_index_flags_cannot_hide_unreviewed_source_changes(self):
        prepared = self.prepare()
        self.author(prepared)
        name = "docs/contracts/manifest.json"
        git(self.integration, "update-index", "--assume-unchanged", name)
        # Preserve the admitted manifest itself: the flag is enough to make
        # the claimed complete Git working-tree inventory untrustworthy.
        with self.assertRaisesRegex(engine.ExecutionError, "index flags"):
            self.seal()
        self.assertEqual(git(self.integration, "rev-parse", "HEAD"), self.parent)

    def test_replacement_requires_real_acceptance_finish_admission_then_restores_parent_gates(self):
        import workflow_source_obligations as obligations
        from workflow_task_acceptance import produce
        from workflow_worker_results import receipt_path
        prepared = self.prepare()
        self.author(prepared)
        self.seal()
        assignment = self.replacement()
        directory = revision._directory(self.run, "SLICE-001", self.dispatch["dispatch_id"], "source")
        carry = read(directory / "carry.json")
        review = self.run / "context/replacement-review.json"
        write(review, {"schema": obligations.REVIEW, "dispatch_id": self.env_dispatch["dispatch_id"],
                       "carry_sha256": carry["sha256"], "assignment_digest": assignment["assignment_digest"],
                       "original_criteria": {"core-check": ["replacement-check"]},
                       "operation_criteria": ["replacement-check"], "reviews": {
                           "original_environment_operation": "The exact executable value check is preserved.",
                           "original_oracle": "The same command observes the new candidate.",
                           "criteria_preservation": "The original executable criterion maps one to one."}})
        bound = obligations.bind_source_verification(self.run, "SLICE-001", self.env_dispatch["dispatch_id"],
                                                     "WAVE-002", "TASK-002", review, self.session)
        args = (self.run, "SLICE-001", self.env_dispatch["dispatch_id"], bound["path"])
        with self.assertRaises((OSError, WorkflowError, engine.ExecutionError)):
            obligations.observe_replacement_verification(*args)
        self.start(assignment)
        (Path(assignment["worktree"]) / "pair.py").write_text("VALUE = 1\n")
        produced = produce(engine.assignment_path(self.run, "SLICE-001", "WAVE-002", "TASK-002"),
                           "source-fixture-TASK-002")
        self.assertEqual(produced["outcome"], "passed")
        received, termination = self.intake(assignment, "implemented")
        engine.finish_task(self.run, "SLICE-001", "WAVE-002", "TASK-002",
                           receipt_path(assignment, received["attempt"]), "feat: replacement",
                           termination=termination, session_identity=self.session)
        with self.assertRaises((OSError, WorkflowError, engine.ExecutionError)):
            obligations.observe_replacement_verification(*args)
        engine.admit_task(self.run, "SLICE-001", "WAVE-002", "TASK-002", termination)
        proof = obligations.observe_replacement_verification(*args)
        self.assertFalse(proof["original_task_completed"])
        self.assertTrue(proof["replacement_task_completed"])
        self.assertEqual(obligations.observe_replacement_verification(*args, admitted=proof), proof)
        self.repair.complete_remediation(self.run, "SLICE-001", self.dispatch["dispatch_id"],
                                         "succeeded", "evidence/source-seal.json", 1)
        self.repair.complete_remediation(self.run, "SLICE-001", self.env_dispatch["dispatch_id"],
                                         "succeeded", bound["path"], 1)
        control = self.repair._load_control(self.run, "SLICE-001")
        self.assertIn("design", {row["surface"] for row in control["invalidations"]})


if __name__ == "__main__":
    unittest.main()
