"""Real completed-test Git seals and repair accounting; native peers are explicit stubs."""
import copy
import hashlib
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worktree/scripts"))
import repair_control as control
import repair_replanning as owner
import test_workflow_completed_test_revision as completed_fixture
import workflow_execution as engine
from workflow_state import digest, read, write, WorkflowError
from test_repair_control import failure_payload


class DraftFormatTests(unittest.TestCase):
    def setUp(self):
        self.f = completed_fixture.CompletedTestRevisionTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        f = self.f
        self.run, self.execution = f.run, f.execution
        self.plan = self.run / "plans/SLICE-002.plan.v1.md"
        self.plan.parent.mkdir(parents=True)
        self.tail = b"## Task Graph\n\n### TASK-001: Preserve original work\n\nAll checks and ownership remain exact.\n"
        self.plan.write_bytes(b"# Plan v1\n\nOriginal prose.\n\n" + self.tail)
        for suffix, raw in ((".lock", b"locked\n"), (".acceptance.json", b'{"original":"acceptance"}\n'),
                            (".validation.json", b'{"original":"validation"}\n')):
            Path(str(self.plan) + suffix).write_bytes(raw)
        f.plan_sha = hashlib.sha256(self.plan.read_bytes()).hexdigest()
        f.original.update(plan_path=str(self.plan), plan_digest=f.plan_sha)
        f.basis_value["plan_digest"] = f.plan_sha
        f.basis = engine.canonical_digest(f.basis_value)
        write(self.run / "bases" / self.execution / (f.basis + ".json"), f.basis_value)
        self.basis_pointer = self.run / "objective-impact/execution" / (self.execution + ".json")
        write(self.basis_pointer, {"schema": "workflow/execution-basis-pointer-v2",
            "sha256": f.basis, "path": f"bases/{self.execution}/{f.basis}.json"})
        self.current_basis = copy.deepcopy(f.basis_value)
        write(engine.coordinator_path(self.run, self.execution), f.original)
        f.authority["fingerprints"].update(plan="sha256:" + f.plan_sha, basis="sha256:" + f.basis)
        f.retired["failure"]["candidate_plan"] = f.plan_sha
        f.checks[-1].update(plan_sha256=f.plan_sha, basis_sha256=f.basis)
        f.reference = digest(f.intent)
        write(self.run / "factory/compositions" / f.reference / "intent.json", f.intent)
        f.declaration["composition_reference"] = f.reference
        write(f.declaration_path, f.declaration)
        self.phase = {"current_execution": self.execution, "current_phase": "sdlc-create-plan",
                      "status": "running", "needs_human": False, "checkpoint_id": "checkpoint-0002",
                      "fingerprint_ids": [k + ":" + v for k, v in f.authority["fingerprints"].items()]}
        # Existing completed-test fixture stubs external composition/native
        # authority. Here the new parser/context/seal/history and all repair
        # capture, classification, dispatch, completion and LIFO writes are real.
        patches = [mock.patch.object(control, "_validate_worker_failure"),
                   mock.patch("workflow_continuation.feature_ids", return_value=[self.execution]),
                   mock.patch.object(control, "_phase_state", side_effect=lambda *_: copy.deepcopy(self.phase)),
                   mock.patch("workflow_objectives.authorize_coordinator", return_value=({"logical_project_root": str(f.repo)}, {})),
                   mock.patch("workflow_objectives.check_dispatch"),
                   mock.patch("workflow_publication._basis", side_effect=lambda *_: f.basis),
                   mock.patch("workflow_support_revision._basis", side_effect=lambda *_: copy.deepcopy(self.current_basis)),
                   mock.patch.object(control, "_source_invalidation_continuation", return_value=None),
                   mock.patch.object(control, "_source_obligation_call", return_value=None),
                   mock.patch.object(control, "_carried_verification_required", return_value=False)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        payload = failure_payload(proposed="TEST_DEFECT", lifecycle="waves_completed", commit=f.head)
        payload.update(execution_id=self.execution, fingerprints=copy.deepcopy(f.authority["fingerprints"]))
        self.parent_event = control.record_failure_event(self.run, payload)["event"]
        parent_class = control.classify_failure(self.run, self.execution, self.parent_event["event_id"])["classification"]
        self.parent = control.begin_remediation(self.run, self.execution, parent_class["classification_id"],
            "localized", "Correct the inherited launcher without changing assertions.", "evidence/cause.json")
        f.dispatch, f.classification = self.parent["attempt"]["dispatch_id"], parent_class["classification_id"]
        f.authority.update(dispatch_id=f.dispatch, classification_id=f.classification)
        f.retired["authority"]["dispatch_id"] = f.dispatch
        prepared = f.prepare()
        f.edit_review(prepared)
        self.sealed = f.seal()
        self.draft = self.run / "plans/SLICE-002.plan.v2.md"
        self.rejected = b"# Plan v2\n\nNew revision prose.\n\n\nOriginal obligations remain.\n\n" + self.tail
        self.draft.write_bytes(self.rejected)
        for suffix in (".acceptance.json", ".validation.json"):
            Path(str(self.draft) + suffix).write_bytes(Path(str(self.plan) + suffix).read_bytes())
        self.config = f.root / "markdownlint.json"
        self.config.write_text('{"default":true,"MD013":false}\n')
        self.checker = f.root / "markdownlint"
        self.checker.write_text("fixture checker identity; never executed\n")
        self.command = {"argv": [str(self.checker), "--config", str(self.config), str(self.draft)],
                        "cwd": str(f.repo), "exit_code": 1, "stdout": "", "stderr":
                        f"{self.draft}:5 error MD012/no-multiple-blanks Multiple consecutive blank lines [Expected: 1; Actual: 2]\n",
                        "native_chunk": "fixture", "provenance": "retained combined diagnostic"}
        self.value = {"schema": owner.DRAFT, "draft_path": str(self.draft.relative_to(self.run)),
                      "preimage": self.artifact("rejected.md", self.rejected),
                      "config": self.artifact("config.json", self.config.read_bytes()),
                      "command_evidence": self.artifact("command.json", self.command),
                      "line": 5, "output_provenance": "retained-combined-diagnostic"}
        self.observed = self.run / "context/observation.json"
        write(self.observed, self.value)

    def artifact(self, name, value):
        path = self.run / "context" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(value, bytes):
            path.write_bytes(value)
            path.chmod(0o600)
        else:
            write(path, value)
        return {"reference": str(path.relative_to(self.run)), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

    def capture(self, kind="draft-format", review=None):
        payload = failure_payload(proposed="VALIDATION_DEFECT", component="plan-prose",
            independent="The new draft has one extra blank; the sealed test correction and all original checks are unchanged.")
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints", "operation"):
            payload.pop(key)
        return control.capture_replan_failure(self.run, self.execution, payload, self.observed, kind=kind, helper_review=review)

    def charge(self, review=None):
        event = self.capture(review=review)["event"]
        classification = control.classify_failure(self.run, self.execution, event["event_id"])["classification"]
        self.assertEqual(classification["corrective_mode"], "revision_plan_repair")
        self.assertEqual(classification["next_recommended_skill"], "sdlc-create-plan")
        return event, control.begin_remediation(self.run, self.execution, classification["classification_id"],
            "localized", "Remove only the reported extra prose blank and rerun the same lint.", "context/observation.json")

    def verification(self, *, command_delta=None, raw=None):
        corrected = self.rejected.replace(b"prose.\n\n\n", b"prose.\n\n") if raw is None else raw
        self.draft.write_bytes(corrected)
        command = {**self.command, "exit_code": 0, "stdout": "", "stderr": "", **(command_delta or {})}
        value = {"schema": owner.DRAFT_VERIFICATION, "observation_sha256": digest(self.value),
                 "corrected": self.artifact("corrected.md", corrected),
                 "command_evidence": self.artifact("verification-command.json", command)}
        path = self.run / "context" / (digest(value) + ".json")
        write(path, value)
        return str(path.relative_to(self.run))

    def test_completed_seal_draft_counts_and_exact_lint_restores_pending_parent(self):
        history = {p: p.read_bytes() for p in (self.f.wave_path, self.f.task_path, self.plan,
                    Path(str(self.plan) + ".acceptance.json"), Path(str(self.plan) + ".validation.json"))}
        event, charged = self.charge()
        self.assertEqual(event["operation"], "markdownlint-plan-draft")
        self.assertEqual(event["execution_lifecycle"], "revision_replanning")
        self.assertEqual(charged["control"]["feature_dispatches"], 2)
        self.assertEqual(charged["attempt"]["ordinal"], 1)
        dispatch = charged["attempt"]["dispatch_id"]
        before = control._control_path(self.run, self.execution).read_bytes()
        reference = self.verification()
        for plan in (self.plan, self.draft):
            for suffix in (".resource-scopes.json", ".candidate-preservation.json"):
                sidecar = Path(str(plan) + suffix)
                sidecar.write_text("{}\n")
                with self.subTest(sidecar=sidecar.name), self.assertRaises(control.RepairControlError):
                    control.complete_remediation(self.run, self.execution, dispatch, "succeeded", reference)
                sidecar.unlink()
                self.assertEqual(before, control._control_path(self.run, self.execution).read_bytes())
        for delta in ({"exit_code": 1}, {"exit_code": False}, {"argv": ["different"]}, {"stderr": "MD013\n"}):
            with self.subTest(delta=delta), self.assertRaises(control.RepairControlError):
                control.complete_remediation(self.run, self.execution, dispatch, "succeeded", self.verification(command_delta=delta))
            self.assertEqual(before, control._control_path(self.run, self.execution).read_bytes())
        with self.assertRaises(control.RepairControlError):
            control.complete_remediation(self.run, self.execution, dispatch, "succeeded",
                self.verification(raw=self.rejected.replace(b"All checks", b"Changed checks")))
        self.assertEqual(before, control._control_path(self.run, self.execution).read_bytes())
        reference = self.verification()
        done = control.complete_remediation(self.run, self.execution, dispatch, "succeeded", reference)
        self.assertEqual(done["resumed_dispatch_id"], self.f.dispatch)
        self.assertEqual(done["control"]["feature_dispatches"], 2)
        self.assertEqual(done["control"]["active_blocker"], self.parent["control"]["active_blocker"])
        self.assertEqual(done["control"]["invalidations"], charged["control"]["invalidations"])
        self.assertTrue(all(row in done["control"]["invalidations"] for row in self.parent["control"]["invalidations"]))
        self.assertEqual({row["surface"] for row in done["control"]["invalidations"]},
                         {row["surface"] for row in self.parent["control"]["invalidations"]})
        self.assertEqual({p: p.read_bytes() for p in history}, history)
        self.assertEqual(owner.historical(control, self.run, event)["kind"], "draft-format")
        self.assertFalse(control.complete_remediation(self.run, self.execution, dispatch, "succeeded", reference)["updated"])
        self.assertFalse(self.capture()["created"])
        self.assertEqual(completed_fixture.git(self.f.repo, "rev-parse", "HEAD"), self.sealed["head"])

    def test_historical_replay_uses_retained_prefix_reader(self):
        import workflow_completed_test_revision as completed
        event, charged = self.charge()
        control.complete_remediation(self.run, self.execution, charged["attempt"]["dispatch_id"],
                                     "succeeded", self.verification())
        with mock.patch.object(completed, "_completed", wraps=completed._completed) as reader:
            self.assertEqual(owner.historical(control, self.run, event)["kind"], "draft-format")
            self.assertTrue(reader.call_args_list)
            self.assertTrue(all(call.kwargs == {"historical": True} for call in reader.call_args_list))
        self.assertEqual(control._load_control(self.run, self.execution)["feature_dispatches"], 2)

    def test_locked_task_sidecar_preimage_and_other_lint_changes_deny_before_effects(self):
        before = control._control_path(self.run, self.execution).read_bytes()
        targets = [(Path(str(self.draft) + ".lock"), b"locked\n"),
                   (Path(str(self.draft) + ".resource-scopes.json"), b"{}\n"),
                   (Path(str(self.plan) + ".candidate-preservation.json"), b"{}\n"),
                   (self.draft, self.rejected.replace(b"All checks", b"Weakened checks")),
                   (Path(str(self.draft) + ".acceptance.json"), b"{}\n"),
                   (Path(str(self.draft) + ".validation.json"), b"{}\n")]
        for path, raw in targets:
            original = path.read_bytes() if path.exists() else None
            path.write_bytes(raw)
            with self.subTest(path=path.name), self.assertRaises(control.RepairControlError):
                self.capture()
            if original is None:
                path.unlink()
            else:
                path.write_bytes(original)
        bad = self.rejected.replace(b"All checks", b"Weakened checks")
        self.draft.write_bytes(bad)
        changed = {**self.value, "preimage": self.artifact("changed.md", bad)}
        write(self.observed, changed)
        with self.assertRaisesRegex(control.RepairControlError, "task definitions"):
            self.capture()
        self.draft.write_bytes(self.rejected)
        for delta in ({"line": 6}, {"output_provenance": "independent-stdout-stderr"},
                      {"config": self.artifact("disabled-config.json", {"default": True, "MD012": False})},
                      {"command_evidence": self.artifact("other-lint.json", {**self.command, "stderr": "MD013\n"})}):
            write(self.observed, {**self.value, **delta})
            with self.subTest(delta=delta), self.assertRaises(control.RepairControlError):
                self.capture()
        write(self.observed, self.value)
        with self.assertRaises(control.RepairControlError):
            self.capture(kind="owner-gap")
        self.assertEqual(before, control._control_path(self.run, self.execution).read_bytes())
        self.assertFalse((self.run / "repairs" / self.execution / "replan-failures").exists())

    def test_head_phase_basis_parent_and_quiescence_are_rechecked(self):
        path = engine.coordinator_path(self.run, self.execution)
        original = read(path)
        for delta in ({"integration_head": self.f.head}, {"active_wave": "WAVE-001"},
                      {"status": "waves_running"}, {"factory_replan_from": None}, {"completed_test_revisions": []}):
            write(path, {**original, **delta})
            with self.subTest(delta=delta), self.assertRaises(control.RepairControlError):
                self.capture()
        write(path, original)
        self.phase["current_phase"] = "sdlc-implement-plan"
        with self.assertRaises(control.RepairControlError):
            self.capture()
        self.phase["current_phase"] = "sdlc-create-plan"
        with mock.patch("workflow_publication._basis", return_value="f" * 64), self.assertRaises(control.RepairControlError):
            self.capture()
        config = self.config.read_bytes()
        self.config.write_text('{"default":false}\n')
        with self.assertRaises(control.RepairControlError):
            self.capture()
        self.config.write_bytes(config)
        with mock.patch.object(control, "_pending_repair", return_value=({"classification_id": "f" * 64},
                                {"dispatch_id": self.f.dispatch})), self.assertRaises(control.RepairControlError):
            self.capture()
        for target in ("workflow_resources.require_released", "workflow_validation.require_quiescent",
                       "workflow_deferred_writers.require_no_live_writers", "workflow_composition.execution_quiescent"):
            with mock.patch(target, side_effect=WorkflowError("ACTIVE", "owned work active")), self.assertRaises(control.RepairControlError):
                self.capture()
        event = self.capture()["event"]
        self.draft.write_bytes(self.rejected + b"changed\n")
        with self.assertRaises(control.RepairControlError):
            control.classify_failure(self.run, self.execution, event["event_id"])
        self.assertEqual(control._load_control(self.run, self.execution)["feature_dispatches"], 1)

    def test_publication_cut_replays_same_event_without_count_and_verification_is_immutable(self):
        store = control._store_immutable
        def cut(path, *args):
            if path.parent.name == "replan-publications":
                raise RuntimeError("publication cut")
            return store(path, *args)
        with mock.patch.object(control, "_store_immutable", side_effect=cut), self.assertRaisesRegex(RuntimeError, "publication cut"):
            self.capture()
        event, charged = self.charge()
        self.assertEqual(charged["control"]["feature_dispatches"], 2)
        reference = self.verification()
        control.complete_remediation(self.run, self.execution, charged["attempt"]["dispatch_id"], "succeeded", reference)
        value = read(self.run / reference)
        value["command_evidence"] = self.artifact("foreign-command.json", {**self.command, "exit_code": 0, "stdout": "", "stderr": ""})
        write(self.run / reference, value)
        with self.assertRaises(control.RepairControlError):
            control.complete_remediation(self.run, self.execution, charged["attempt"]["dispatch_id"], "succeeded", reference)
        self.assertEqual(owner.historical(control, self.run, event)["kind"], "draft-format")

    def test_reviewed_helper_drift_is_diagnostic_only_with_selected_basis_retained(self):
        path = next(iter(self.current_basis["identities"]))
        before = self.current_basis["identities"][path]
        self.current_basis["identities"][path] = "f" * 64
        review = self.run / "context/helper-review.json"
        value = {"schema": owner.REVIEW, "execution_id": self.execution,
                 "basis_sha256": self.f.basis, "sealed_sha256": self.sealed["sha256"],
                 "files": {path: {"before": before, "after": "f" * 64}},
                 "code_review": "passed", "security_review": "passed",
                 "checks": [{"command": "focused source owner regression", "outcome": "passed"}]}
        write(review, value)
        retained_paths = [self.basis_pointer, engine.coordinator_path(self.run, self.execution),
                          self.f.wave_path, self.f.task_path, *sorted((self.run / "bases").rglob("*.json"))]
        retained = {p: p.read_bytes() for p in retained_paths}
        ledger_before = control._control_path(self.run, self.execution).read_bytes()
        # The stale selected basis cannot pass ordinary current verification.
        # Only its exact independently reviewed identity delta permits intake;
        # existing derivation/native authority seams remain explicit fixture stubs.
        with mock.patch.object(engine, "_verify_execution_objective_impact",
                               side_effect=WorkflowError("BASIS_STALE", "installed helper identity changed")) as ordinary:
            with self.assertRaises(control.RepairControlError):
                self.capture()
            original = copy.deepcopy(self.current_basis)
            for key, changed in (("plan_digest", "e" * 64), ("extra_policy", "changed")):
                self.current_basis[key] = changed
                with self.subTest(key=key), self.assertRaises(control.RepairControlError):
                    self.capture(review=review)
                self.current_basis = copy.deepcopy(original)
            for delta in ({"files": {}}, {"checks": []}, {"basis_sha256": "e" * 64}, {"security_review": "pending"}):
                write(review, {**value, **delta})
                with self.subTest(delta=delta), self.assertRaises(control.RepairControlError):
                    self.capture(review=review)
            write(review, value)
            self.assertEqual(ledger_before, control._control_path(self.run, self.execution).read_bytes())
            event = self.capture(review=review)["event"]
            self.current_basis["identities"][path] = "e" * 64
            with self.assertRaises(control.RepairControlError):
                control.classify_failure(self.run, self.execution, event["event_id"])
            self.current_basis = copy.deepcopy(original)
            _event, charged = self.charge(review=review)
            reference = self.verification()
            done = control.complete_remediation(self.run, self.execution, charged["attempt"]["dispatch_id"],
                                                "succeeded", reference)
            self.assertEqual(done["resumed_dispatch_id"], self.f.dispatch)
            ordinary.assert_not_called()
        self.assertEqual({p: p.read_bytes() for p in retained_paths}, retained)
        self.assertEqual(set((self.run / "bases").rglob("*.json")), {p for p in retained_paths if p.parent.parent.name == "bases"})
        self.assertEqual(completed_fixture.git(self.f.repo, "rev-parse", "HEAD"), self.sealed["head"])
        proof = owner.historical(control, self.run, event)
        self.assertEqual(proof["context"]["basis"], self.f.basis_value)
        self.assertEqual(proof["context"]["helper_delta"], value["files"])


if __name__ == "__main__":
    unittest.main()
