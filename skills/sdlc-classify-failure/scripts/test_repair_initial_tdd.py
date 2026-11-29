"""Real-Git prepared continuation; native archive bytes are an explicit fixture."""
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import unittest
from unittest import mock
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worktree/scripts"))
import repair_control as owner
import repair_initial_tdd as initial
import workflow_execution as engine
from workflow_state import digest, read, write
from test_repair_control import failure_payload, validation_diagnosis
import test_workflow_contracts as contracts
from test_workflow_fixture import prepare_execution, phase_checkpoint
from test_workflow_author_native import SESSION, ARCHIVE


class InitialTDDContinuationTests(unittest.TestCase):
    def setUp(self):
        f = contracts.DirectExecutionTests()
        f.workflow_owner = "agentic-sdlc"
        accept = contracts.objectives.accept
        def accept_uuid(project, home, workflow_owner, session, *args, **kwargs):
            # Bind one synthetic UUID from original acceptance onward so the
            # real archive namespace reader needs no private-function mock.
            f.session = SESSION
            environment = mock.patch.dict(os.environ, {"CODEX_THREAD_ID": SESSION})
            environment.start()
            f.addCleanup(environment.stop)
            return accept(project, home, workflow_owner, SESSION, *args, **kwargs)
        with mock.patch.object(contracts.objectives, "accept", side_effect=accept_uuid):
            f.setUp()
        self.addCleanup(f.doCleanups)
        self.addCleanup(f.tearDown)
        self.f, self.run = f, f.run_dir
        f.plan.write_text(f.plan.read_text().replace("## Task Graph", "- Initial TDD write claims: exact: tests/test_initial.py\n\n## Task Graph"))
        self.coordinator = prepare_execution(self.run, f.project, "FEAT-001", f.plan, 4, session=f.session)
        import workflow_impact as impact
        receipt, _ = impact.verify_current(self.run, f.project, execution_id="FEAT-001")
        pointer = read(self.run / "objective-impact/execution/FEAT-001.json")
        phase_checkpoint(self.run, {"current_phase": "sdlc-tdd", "status": "running", "fingerprint_ids": [
            "requirements:sha256:" + receipt["requirements_sha256"], "design:sha256:" + receipt["design_sha256"],
            "plan:sha256:" + self.coordinator["plan_digest"], "basis:sha256:" + pointer["sha256"]]},
                         execution_id="FEAT-001", session=f.session)
        p = mock.patch("workflow_transition.runtime_session_identity", return_value=f.session)
        p.start(); self.addCleanup(p.stop)
        self.checkout = Path(self.coordinator["integration_worktree"])
        (self.checkout / "tests").mkdir()
        (self.checkout / "tests/test_initial.py").write_text("def test_original():\n    assert True\n")
        self.contract = self.artifact("original-contract", {"observations": 60, "scope": "harness-only", "acceptance_transferred": False})
        self.ancestor = self.pending("membership", "original unknown observation")
        control = owner._load_control(self.run, "FEAT-001")
        control["active_blocker"]["active_seconds"] = 7
        control["active_blocker"]["time_limit_seconds"] = 300
        owner._write_json_atomic(owner._control_path(self.run, "FEAT-001"), control)
        self.parent = self.pending("cleanup", "independent cleanup ordering")
        self.before = owner._load_control(self.run, "FEAT-001")
        context = initial._context(SimpleNamespace(**vars(owner)), self.run, "FEAT-001")
        diagnosis = owner._load_diagnosis(self.run, "FEAT-001", self.ancestor[1]["diagnosis_id"], self.ancestor[0])
        self.review = {"schema": initial.REVIEW, "execution_id": "FEAT-001",
            "ancestor_suspension_id": self.before["suspended_repairs"][0],
            "ancestor_event_id": self.ancestor[0]["event_id"], "ancestor_dispatch_id": self.ancestor[2]["dispatch_id"],
            "parent_event_id": self.parent[0]["event_id"], "parent_classification_id": self.parent[1]["classification_id"],
            "parent_dispatch_id": self.parent[2]["dispatch_id"],
            "original_obligation": {"expected": self.ancestor[0]["expected"],
                "regression_oracle": diagnosis["regression_oracle"], "required_regression_test": diagnosis["required_regression_test"]},
            "native_session": SESSION, "archive": ARCHIVE,
            "records": [], "operations": [],
            "contract": self.contract,
            "causal_evidence": [self.artifact("current-cause", {"current_predicate": "state_format", "historical_token": None})],
            "verification_dependency_evidence": "The newly proven current predicate prevents the unchanged original full verification.",
            "independent_parent_evidence": "Membership parsing is independent of the unresolved cleanup ordering transition."}
        archive = [{"type": "session_meta", "payload": {"id": self.review["native_session"]}}]
        for index, kind in enumerate(("verification", "diagnostic")):
            call_id = "call_fixture_" + kind
            command = "fixture read-only native trial " + kind
            call = {"type": "custom_tool_call", "name": "exec", "call_id": call_id, "input": command}
            result = {"chunk_id": kind, "wall_time_seconds": 1, "exit_code": 0, "output": "retained fixture wrapper output"}
            output = {"type": "custom_tool_call_output", "call_id": call_id, "output": [
                {"type": "input_text", "text": "Script completed\nWall time 1 seconds\nOutput:\n"},
                {"type": "input_text", "text": json.dumps(result)}]}
            line = len(archive) + 1
            for payload in (call, output):
                row = {"type": "response_item", "payload": payload}
                archive.append(row)
                raw = (json.dumps(row) + "\n").encode()
                self.review["records"].append({"line": len(archive), "sha256": hashlib.sha256(raw).hexdigest(),
                    "type": payload["type"], "call_id": call_id})
            self.review["operations"].append({"kind": kind,
                "chain": [{"call": line, "output": line + 1, "output_index": 1,
                    "input_sha256": hashlib.sha256(command.encode()).hexdigest(), "chunk_id": kind, "poll_session_id": None}],
                "exit_code": 0,
                "invocation": self.artifact(kind + "-invocation", {"returncode": 1, "argv": ["fixture-python", "/private/fixture.py"], "cwd": "/private",
                    "started_at": "2026-01-01T00:00:00Z", "completed_at": "2026-01-01T00:00:01Z"}),
                "qualification": self.artifact(kind + "-qualification", {"quiescent": True, "scope": "harness-only",
                    "status": "qualification_failed", "records": [{"expected_observed": False}], "pending_product_obligations": ["original"]}),
                "outcome": self.artifact(kind + "-outcome", {"session_quiescent": True, "memory_observer_reaped": True,
                    "memory_observer_exit": 0, "owner_error": False, "scope": "harness-only", "session_status": "qualification_failed",
                    "harness_predicates_observed": False, "status": "session_evidence_retained", "pending_product_obligations": ["original"]}),
                "artifacts": [self.artifact(kind + "-source", {"source_pin": kind})],
                "closure": "Fixture owner retained direct-child, descriptor and observer cleanup; no native acceptance is asserted."})
            operation = self.review["operations"][-1]
            actual = context["candidate_files"]["tests/test_initial.py"]
            entry = operation["artifacts"][0]
            launch = self.artifact(kind + "-launch", {"scope": "harness-only", "observations": 60, "operation": kind,
                "pins": {"python": {"path": "/private/fixture-python"},
                    "root_owner": {"path": "/private/fixture.py", "resolved": "/private/fixture.py",
                        "sha256": entry["sha256"], "bytes": (self.run / entry["reference"]).stat().st_size},
                    "source": {"path": str(self.checkout / "tests/test_initial.py"),
                    "resolved": str(self.checkout / "tests/test_initial.py"), "sha256": actual["sha256"], "bytes": actual["bytes"]}}})
            operation["artifacts"].append(launch)
            argv = ["/private/fixture-python", "-I", "-B", "/private/fixture.py", "/private/launch.json", launch["sha256"]]
            invocation = read(self.run / operation["invocation"]["reference"])
            operation["invocation"] = self.artifact(kind + "-invocation", {**invocation, "argv": argv})
            operation["binding"] = {"native_chain_sha256": digest(operation["chain"]),
                "argv": argv, "cwd": "/private",
                "entrypoint": {"path": "/private/fixture.py", "artifact": operation["artifacts"][0]},
                "launch": launch, "launch_path": "/private/launch.json", "source_pins": {"tests/test_initial.py": "source"},
                "candidate": context["candidate_binding"], "contract_sha256": self.contract["sha256"]}
            outcome = read(self.run / operation["outcome"]["reference"])
            operation["outcome"] = self.artifact(kind + "-outcome", {
                **outcome, "launch_sha256": launch["sha256"]})
        self.archive = b"".join((json.dumps(row) + "\n").encode() for row in archive)
        archive_path = f.home / "sessions" / ARCHIVE
        archive_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        archive_path.write_bytes(self.archive)
        archive_path.chmod(0o600)
        self.path = self.run / "context/initial-tdd-review.json"
        self.sign()
        self.payload = failure_payload(proposed="VALIDATION_DEFECT", operation="new current observation")
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            self.payload.pop(key)

    def artifact(self, name, value):
        p = self.run / "context" / (name + ".json")
        write(p, value)
        return {"reference": str(p.relative_to(self.run)), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}

    def sign(self):
        self.review["review"] = {"subject_sha256": digest({k: v for k, v in self.review.items() if k != "review"}),
            "rationale": "Fixture-only semantic mapping binds original native wrapper and actual selected result; no acceptance.",
            "limits": initial.LIMITS}
        write(self.path, self.review)

    def pending(self, component, hypothesis):
        payload = failure_payload(proposed="VALIDATION_DEFECT", component=component, lifecycle="prepared",
            independent="This cleanup ordering cause is independent of the earlier membership observation.")
        payload.update(phase="sdlc-tdd", integration_commit=self.coordinator["integration_head"],
                       fingerprints=owner._current_fingerprints(self.run, "FEAT-001"))
        payload["evidence_digests"]["original_contract"] = "sha256:" + self.contract["sha256"]
        event = owner.record_failure_event(self.run, payload)["event"]
        diagnosis = owner.record_diagnosis(self.run, validation_diagnosis(event))["diagnosis"]
        classification = owner.classify_failure(self.run, "FEAT-001", event["event_id"], diagnosis["diagnosis_id"])["classification"]
        attempt = owner.begin_remediation(self.run, "FEAT-001", classification["classification_id"], "localized",
                                          hypothesis, "context/" + component + ".json")["attempt"]
        return event, classification, attempt

    def capture(self):
        return owner.capture_initial_tdd_continuation(self.run, "FEAT-001", self.payload, self.path)

    def dispatch(self, event):
        diagnosis = owner.record_diagnosis(self.run, validation_diagnosis(event))["diagnosis"]
        classification = owner.classify_failure(self.run, "FEAT-001", event["event_id"], diagnosis["diagnosis_id"])["classification"]
        return owner.begin_remediation(self.run, "FEAT-001", classification["classification_id"], "localized",
            "Correct newly observed current parser predicate; original token remains unknown.", "context/current-cause.json")

    def test_continuation_counts_original_issue_and_restores_every_pending_obligation(self):
        old = owner._repair_root(self.run, "FEAT-001") / "suspended" / (self.before["suspended_repairs"][0] + ".json")
        original = old.read_bytes()
        # Counterfactual: generic capture cannot alias the suspended issue.
        with self.assertRaisesRegex(owner.RepairControlError, "suspended blocker"):
            owner.record_failure_event(self.run, {**self.ancestor[0], "observed": "new observation",
                "independent_blocker_evidence": "Independent of cleanup, not a new issue allowance."})
        result = self.capture()
        event = result["event"]
        with self.assertRaisesRegex(owner.RepairControlError, "typed capture"):
            owner.record_failure_event(self.run, event)
        args = owner._parser().parse_args(["capture-initial-tdd-continuation", "--run-dir", str(self.run),
            "--execution", "FEAT-001", "--input", str(self.run / "context/current-cause.json"), "--review", str(self.path)])
        self.assertEqual(args.command, "capture-initial-tdd-continuation")
        self.assertEqual(event["blocker_key"], self.ancestor[0]["blocker_key"])
        self.assertEqual(event["operation"], "new-current-observation")
        self.assertNotIn("worker_result", event["evidence_digests"])
        self.assertEqual(result["control"]["active_blocker"]["active_seconds"], 7)
        self.assertEqual(result["control"]["active_blocker"]["time_limit_seconds"], 300)
        c = owner.classify_failure(self.run, "FEAT-001", event["event_id"])["classification"]
        with self.assertRaisesRegex(owner.RepairControlError, "new diagnosis"):
            owner.begin_remediation(self.run, "FEAT-001", c["classification_id"], "localized", "No diagnosis", "context/new.json")
        attempt = self.dispatch(event)["attempt"]
        self.assertEqual(attempt["ordinal"], 2)
        self.assertEqual(self.dispatch(event)["attempt"], attempt)
        self.assertEqual(old.read_bytes(), original)
        with self.assertRaisesRegex(owner.RepairControlError, "active helper repair"):
            owner.complete_remediation(self.run, "FEAT-001", attempt["dispatch_id"], "failed_verification", "context/partial.json")
        # State-machine fixture only: these references are not product qualification.
        done = owner.complete_remediation(self.run, "FEAT-001", attempt["dispatch_id"], "succeeded", "context/fixture-current-oracle.json")
        self.assertEqual(done["resumed_dispatch_id"], self.parent[2]["dispatch_id"])
        self.assertIsNone(done["control"]["active_blocker"]["attempts"][0]["result"])
        done = owner.complete_remediation(self.run, "FEAT-001", self.parent[2]["dispatch_id"], "succeeded", "context/fixture-child-oracle.json")
        self.assertEqual(done["resumed_dispatch_id"], self.ancestor[2]["dispatch_id"])
        self.assertEqual(done["control"]["active_blocker"]["total_attempts"], 2)
        self.assertIsNone(done["control"]["active_blocker"]["attempts"][0]["result"])
        self.assertEqual(old.read_bytes(), original)
        (self.checkout / "tests/test_initial.py").write_text("changed after historical completion\n")
        self.assertFalse(self.capture()["created"], "historical replay must not re-admit old candidate bytes")

    def test_review_drift_unknown_custody_foreign_lineage_and_obligation_deny(self):
        original = copy.deepcopy(self.review)
        before = owner._control_path(self.run, "FEAT-001").read_bytes()
        def foreign_entrypoint():
            operation = self.review["operations"][0]
            artifact = self.review["operations"][1]["artifacts"][0]
            operation["artifacts"].append(artifact)
            operation["binding"]["entrypoint"]["artifact"] = artifact
        def unused_launch():
            operation = self.review["operations"][0]
            launch = self.artifact("unused-launch", {**read(self.run / operation["binding"]["launch"]["reference"]), "operation": "unused"})
            operation["artifacts"].append(launch)
            operation["binding"]["launch"] = launch
            operation["outcome"] = self.artifact("unused-launch-outcome", {
                **read(self.run / operation["outcome"]["reference"]), "launch_sha256": launch["sha256"]})
        cases = [lambda: self.review.update(ancestor_dispatch_id="f" * 64),
                 lambda: self.review["original_obligation"].update(regression_oracle="weaker oracle"),
                 lambda: self.review.update(causal_evidence=[]),
                 lambda: self.review["operations"][0].update(exit_code=1),
                 lambda: self.review["operations"][0]["chain"][0].update(output_index=2),
                 lambda: self.review["operations"][0]["binding"].update(argv=["foreign", "/private/fixture.py"]),
                 lambda: self.review["operations"][0]["binding"].update(candidate={}),
                 lambda: self.review["operations"][0]["binding"].update(contract_sha256="f" * 64),
                 lambda: self.review["operations"][0]["binding"].update(source_pins={"foreign.py": "source"}),
                 lambda: self.review["operations"][0].update(outcome=self.review["operations"][1]["outcome"]),
                 lambda: self.review["operations"][0]["binding"].update(launch_path="/private/unused.json"),
                 foreign_entrypoint, unused_launch]
        for change in cases:
            self.review = copy.deepcopy(original); change(); self.sign()
            with self.subTest(review=self.review["review"]["subject_sha256"]), self.assertRaises(owner.RepairControlError):
                self.capture()
            self.assertEqual(owner._control_path(self.run, "FEAT-001").read_bytes(), before)
        self.review = copy.deepcopy(original)
        self.review["operations"][0]["outcome"] = self.artifact("unreaped", {
            **read(self.run / original["operations"][0]["outcome"]["reference"]), "memory_observer_reaped": False})
        self.sign()
        with self.assertRaisesRegex(owner.RepairControlError, "unknown custody"):
            self.capture()
        self.review = original; self.sign()
        p = self.run / original["causal_evidence"][0]["reference"]
        p.write_text("{}\n")
        with self.assertRaises(owner.RepairControlError):
            self.capture()
        self.assertEqual(owner._control_path(self.run, "FEAT-001").read_bytes(), before)

    def test_live_candidate_phase_and_task_history_recheck_before_dispatch(self):
        result = self.capture()
        event = result["event"]
        p = self.checkout / "tests/test_initial.py"
        original = p.read_bytes(); p.write_text("different current candidate\n")
        with self.assertRaisesRegex(owner.RepairControlError, "candidate or authority changed"):
            owner.classify_failure(self.run, "FEAT-001", event["event_id"])
        p.write_bytes(original)
        path = engine.task_path(self.run, "FEAT-001", "WAVE-001", "TASK-001")
        state = read(path); write(path, {**state, "attempt": 1})
        with self.assertRaises(owner.RepairControlError):
            owner.classify_failure(self.run, "FEAT-001", event["event_id"])
        write(path, state)
        phase_checkpoint(self.run, {"current_phase": "sdlc-implement-plan"}, execution_id="FEAT-001", session=self.f.session)
        with self.assertRaisesRegex(owner.RepairControlError, "unsealed initial TDD"):
            owner.classify_failure(self.run, "FEAT-001", event["event_id"])

    def test_interrupted_publication_replay_suspends_once(self):
        original = owner._store_immutable
        def fail(path, value, label):
            if path.parent.name == "initial-tdd-publications":
                raise OSError("fixture interruption before final publication")
            return original(path, value, label)
        with mock.patch.object(owner, "_store_immutable", side_effect=fail), self.assertRaises(owner.RepairControlError):
            self.capture()
        control = owner._load_control(self.run, "FEAT-001")
        self.assertEqual(len(control["suspended_repairs"]), 2)
        self.assertEqual(self.capture()["control"], control)
        self.assertFalse(self.capture()["created"])

    def test_depth_and_lifetime_ceiling_do_not_renew_ancestor_allowance(self):
        before = owner._control_path(self.run, "FEAT-001").read_bytes()
        with mock.patch.object(owner, "MAX_SUSPENDED_REPAIRS", 1), self.assertRaisesRegex(owner.RepairControlError, "depth exhausted"):
            self.capture()
        self.assertEqual(owner._control_path(self.run, "FEAT-001").read_bytes(), before)
        event = self.capture()["event"]
        chain = owner._load_control(self.run, "FEAT-001")["suspended_repairs"]
        for ordinal in range(2, 11):
            payload = validation_diagnosis(event)
            payload["causal_chain"] = [f"New synthetic remaining predicate extent {ordinal}."]
            payload["evidence_references"] = [f"context/extent-{ordinal}.json"]
            diagnosis = owner.record_diagnosis(self.run, payload)["diagnosis"]
            classification = owner.classify_failure(self.run, "FEAT-001", event["event_id"], diagnosis["diagnosis_id"])["classification"]
            attempt = owner.begin_remediation(self.run, "FEAT-001", classification["classification_id"], "localized",
                f"Repair synthetic extent {ordinal}.", f"context/extent-{ordinal}.json")["attempt"]
            self.assertEqual(attempt["ordinal"], ordinal)
            result = owner.complete_remediation(self.run, "FEAT-001", attempt["dispatch_id"],
                "failed_same_blocker", f"Fixture original oracle still fails at extent {ordinal}.")
            self.assertEqual(result["control"]["suspended_repairs"], chain)
        self.assertEqual(result["control"]["status"], "exhausted")
        queued = owner._continuation().issues(self.run)
        self.assertEqual(len(queued), 1)
        self.assertEqual(queued[0]["blocker_key"], event["blocker_key"])
        self.assertEqual(queued[0]["attempts"], 10)

    def test_proof_and_event_before_control_cuts_reconcile_without_duplicate_frames(self):
        original_store, original_write = owner._store_immutable, owner._write_json_atomic
        before = owner._control_path(self.run, "FEAT-001").read_bytes()
        def before_event(path, value, label):
            if path.parent.name == "events" and value.get("initial_tdd_continuation"):
                raise OSError("fixture cut after proof before event")
            return original_store(path, value, label)
        with mock.patch.object(owner, "_store_immutable", side_effect=before_event), self.assertRaises(owner.RepairControlError):
            self.capture()
        self.assertEqual(owner._control_path(self.run, "FEAT-001").read_bytes(), before)
        def before_control(path, value):
            if path == owner._control_path(self.run, "FEAT-001"):
                raise OSError("fixture cut after event before control")
            return original_write(path, value)
        with mock.patch.object(owner, "_write_json_atomic", side_effect=before_control), self.assertRaises(owner.RepairControlError):
            self.capture()
        self.assertEqual(owner._control_path(self.run, "FEAT-001").read_bytes(), before)
        result = self.capture()
        self.assertEqual(len(result["control"]["suspended_repairs"]), 2)
        self.assertEqual(len(list((self.run / "repairs/FEAT-001/initial-tdd-continuations").glob("*.json"))), 1)
        self.assertFalse(self.capture()["created"])


if __name__ == "__main__":
    unittest.main()
