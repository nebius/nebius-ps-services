"""Real-Git counted amendment chain; native identity and checker reports are fixtures."""
import copy
import hashlib
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worktree/scripts"))
import repair_control as owner
import repair_authored_source as authored
import workflow_execution as engine
import workflow_pending_source as pending
import workflow_revision as revision
import workflow_source_amendment as amendment
from test_repair_control import failure_payload
from test_workflow_source_amendment import AmendmentFixture
from test_workflow_source_revision import bootstrap
from test_workflow_execution import git
from workflow_state import digest, read, write


class AuthoredSourceTests(AmendmentFixture):
    checker = "tools/validator/check.py"
    dependency = "tools/validator/core.py"

    def setUp(self):
        original = bootstrap.SdlcContractPreparationTests.setUp
        def seeded(fixture):
            original(fixture)
            for name in (self.checker, self.dependency):
                path = fixture.repo / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"# Frozen preexisting validator fixture\n")
            git(fixture.repo, "add", "-A")
            git(fixture.repo, "commit", "-qm", "fixture: preexisting validator")
            fixture.base = git(fixture.repo, "rev-parse", "HEAD")
            git(fixture.repo, "push", "-q", "origin", "main")
        with mock.patch.object(bootstrap.SdlcContractPreparationTests, "setUp", seeded):
            super().setUp()
        patch = mock.patch("workflow_transition.runtime_session_identity", return_value=self.session)
        patch.start()
        self.addCleanup(patch.stop)
        self.observation_path = self.emit_observation("failed", success=False)

    def emit_observation(self, name, *, success):
        names = set(self.authored) | {self.checker, self.dependency}
        if success:
            names.remove("docs/contracts/manifest.v2.json")
        inputs = {name_: hashlib.sha256((self.integration / name_).read_bytes()).hexdigest() for name_ in sorted(names)}
        report = self.run / ("evidence/" + name + "-report.json")
        invocation = self.run / ("evidence/" + name + "-invocation.json")
        write(report, {"status": "pass" if success else "fail", "errors": [] if success else ["Stale maintained digest"],
                       "inputs": inputs, "evidence_boundary": "Synthetic checker report; no product oracle execution"})
        write(invocation, {"exit_code": 0 if success else 1, "json_output": str(report.relative_to(self.run)),
            "command": [sys.executable, "-B", str(self.integration / self.checker), "--project-root", str(self.integration),
                        "--json-output", str(report)]})
        observation = self.run / ("context/" + name + "-observation.json")
        write(observation, {"schema": authored.OBSERVATION, **{
            key: {"reference": str(path.relative_to(self.run)), "sha256": digest(read(path))}
            for key, path in (("report", report), ("invocation", invocation))}})
        return observation

    def payload(self):
        value = failure_payload(proposed="VALIDATION_DEFECT", component="prepared-metadata-amendment",
            independent="The missing maintained-provenance owner is distinct from the source contract omission.")
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            value.pop(key)
        return value

    def capture(self, payload=None, review=None):
        return owner.capture_authored_source_failure(self.run, "SLICE-001", payload or self.payload(),
                                                      self.observation_path, self.amendment_path, helper_review=review)

    def charge(self, event):
        classification = owner.classify_failure(self.run, "SLICE-001", event["event_id"])["classification"]
        self.assertEqual(classification["corrective_mode"], "source_amendment_repair")
        self.assertEqual(classification["invalidates"], self.classification["invalidates"])
        attempt = owner.begin_remediation(self.run, "SLICE-001", classification["classification_id"], "localized",
            "Qualify only the exact authored source amendment owner.", "evidence/owner-regression.json")["attempt"]
        return classification, attempt

    def adopt_restore(self, event):
        classification, attempt = self.charge(event)
        receipt = amendment.amend_prepared_source(self.run, "SLICE-001", classification["classification_id"],
                                                  attempt["dispatch_id"], self.session)
        self.assertEqual(amendment.amend_prepared_source(self.run, "SLICE-001", classification["classification_id"],
                                                        attempt["dispatch_id"], self.session), receipt)
        with self.assertRaises(engine.ExecutionError):
            revision.observe_pending_revision(self.run, "SLICE-001")
        completed = owner.complete_remediation(self.run, "SLICE-001", attempt["dispatch_id"], "succeeded",
            "evidence/synthetic-owner-qualification.json")
        self.assertEqual(completed["resumed_dispatch_id"], self.dispatch["dispatch_id"])
        return classification, attempt, receipt

    def successful_observation(self):
        path = self.emit_observation("success", success=True)
        review = read(self.review_path)
        review["validation_observation"] = str(path)
        write(self.review_path, review)
        return path

    def test_counted_amendment_restores_spec_then_requires_original_validation_for_seal(self):
        before = owner._load_control(self.run, "SLICE-001")
        event = self.capture()["event"]
        self.assertEqual(self.capture()["event"], event)
        classification, attempt, receipt = self.adopt_restore(event)
        self.assertEqual(attempt["ordinal"], 1)
        control = owner._load_control(self.run, "SLICE-001")
        self.assertEqual(control["feature_dispatches"], before["feature_dispatches"] + 1)
        self.assertEqual(control["suspended_repairs"], before["suspended_repairs"])
        self.assertTrue(all(row in control["invalidations"] for row in before["invalidations"]))
        self.assertEqual({row["surface"] for row in control["invalidations"]},
                         {row["surface"] for row in before["invalidations"]})
        self.apply_amendment(receipt)
        with self.assertRaises((engine.ExecutionError, FileNotFoundError)):
            self.seal()
        self.assertFalse((self.directory / "commit.json").exists())
        observation = self.successful_observation()
        proof = owner.verify_authored_source_validation(self.run, "SLICE-001", classification["classification_id"],
                                                        attempt["dispatch_id"], observation)
        sealed = self.seal()
        self.assertEqual(self.seal(), sealed)
        self.assertEqual(sealed["replacement"]["amendment_sha256"], receipt["sha256"])
        self.assertEqual(proof["schema"], "agentic-sdlc/authored-source-validation-v1")
        self.assertEqual((self.directory / "prepare.json").read_bytes(), self.prepare_bytes)
        self.assertEqual((self.integration / self.manifest_name).read_bytes(), self.original_manifest)
        self.assertEqual(self.capture()["event"], event)
        self.assertEqual(owner._load_event(self.run, "SLICE-001", event["event_id"]), event)

    def test_reviewed_helper_drift_actual_count_and_adoption_do_not_mutate_candidate(self):
        before = pending._original_identities(self.run, "SLICE-001", self.prepared)
        name = str(Path(amendment.__file__).resolve())
        after = {**before, name: "f" * 64}
        review = self.run / "context/helper-review.json"
        write(review, {"schema": pending.REVIEW, "revision_id": self.prepared["revision_id"],
            "prepare_sha256": self.prepared["sha256"], "previous_adoption_sha256": None,
            "files": {name: {"before": before[name], "after": after[name]}},
            "code_review": "passed", "security_review": "passed",
            "checks": [{"command": "Synthetic exact helper identity fixture", "outcome": "passed"}]})
        with mock.patch("workflow_impact._identity_files", return_value=after):
            with self.assertRaises(owner.RepairControlError):
                self.capture()
            event = self.capture(review=review)["event"]
            _, _, receipt = self.adopt_restore(event)
            self.assertEqual({name_: (self.integration / name_).read_bytes() for name_ in self.authored}, self.authored)
            self.apply_amendment(receipt)
            self.successful_observation()
            self.seal()
        self.assertEqual((self.directory / "prepare.json").read_bytes(), self.prepare_bytes)

    def test_input_aliases_and_unrelated_report_publish_nothing(self):
        before = owner._control_path(self.run, "SLICE-001").read_bytes()
        for payload in ({**self.payload(), "ignored": "sentinel"},
                        {**self.payload(), "observed": " " * 65536},
                        {**self.payload(), "execution_lifecycle": "active_task"},
                        {**self.payload(), "authored_source": {"sha256": "0" * 64}}):
            with self.subTest(keys=list(payload)), self.assertRaises(owner.RepairControlError):
                self.capture(payload)
        observation = read(self.observation_path)
        report_path = self.run / observation["report"]["reference"]
        report = read(report_path)
        report["inputs"]["docs/contracts/contract.json"] = "0" * 64
        write(report_path, report)
        observation["report"]["sha256"] = digest(report)
        write(self.observation_path, observation)
        with self.assertRaises(owner.RepairControlError):
            self.capture()
        self.assertEqual(owner._control_path(self.run, "SLICE-001").read_bytes(), before)
        self.assertFalse((owner._repair_root(self.run, "SLICE-001") / "authored-source-failures").exists())
        with self.assertRaises(owner.RepairControlError):
            owner.record_failure_event(self.run, {**self.payload(), "execution_lifecycle": "source_revision_pending"})

    def test_checker_and_declaration_drift_deny_live_admission_but_not_history(self):
        event = self.capture()["event"]
        proof = read(authored._path(owner, self.run, "SLICE-001", event["authored_source"]["sha256"]))
        alias = self.run / "context/identical-declaration-alias.json"
        write(alias, read(self.amendment_path))
        forged = copy.deepcopy(proof)
        forged["amendment"]["reference"] = str(alias.relative_to(self.run))
        identity = owner._digest(forged)
        write(authored._path(owner, self.run, "SLICE-001", identity), forged)
        forged_event = owner.build_failure_event({**event, "authored_source": {"sha256": identity}})
        write(owner._event_path(self.run, "SLICE-001", forged_event["event_id"]), forged_event)
        with self.assertRaisesRegex(owner.RepairControlError, "event provenance changed"):
            owner._load_event(self.run, "SLICE-001", forged_event["event_id"])
        path = self.integration / self.dependency
        original = path.read_bytes()
        path.write_bytes(original + b"# changed\n")
        with self.assertRaises(owner.RepairControlError):
            owner.classify_failure(self.run, "SLICE-001", event["event_id"])
        self.assertEqual(owner._load_event(self.run, "SLICE-001", event["event_id"]), event)
        path.write_bytes(original)
        classification = owner.classify_failure(self.run, "SLICE-001", event["event_id"])["classification"]
        declared = read(self.amendment_path)
        changed = copy.deepcopy(declared)
        changed["reason"] = "Changed after capture"
        write(self.amendment_path, changed)
        with self.assertRaises(owner.RepairControlError):
            owner.begin_remediation(self.run, "SLICE-001", classification["classification_id"], "localized",
                                    "Same repair", "evidence/unchanged.json")
        write(self.amendment_path, declared)
        self.assertEqual(self.charge(event)[1]["ordinal"], 1)

    def test_success_inventory_tool_status_and_current_bytes_cannot_be_weakened(self):
        event = self.capture()["event"]
        classification, attempt, receipt = self.adopt_restore(event)
        self.apply_amendment(receipt)
        path = self.successful_observation()
        original_observation = read(path)
        report_path = self.run / original_observation["report"]["reference"]
        original_report = read(report_path)
        for mutation in (lambda x: x["inputs"].pop(self.metadata_name),
                         lambda x: x["inputs"].update({self.dependency: "0" * 64}),
                         lambda x: x.update(status="fail", errors=["still failed"])):
            report = copy.deepcopy(original_report)
            mutation(report)
            write(report_path, report)
            value = copy.deepcopy(original_observation)
            value["report"]["sha256"] = digest(report)
            write(path, value)
            with self.assertRaises(owner.RepairControlError):
                owner.verify_authored_source_validation(self.run, "SLICE-001", classification["classification_id"],
                                                        attempt["dispatch_id"], path)
        write(report_path, original_report)
        write(path, original_observation)
        metadata = self.integration / self.metadata_name
        preimage = metadata.read_bytes()
        metadata.write_bytes(preimage + b"\n")
        with self.assertRaises(owner.RepairControlError):
            owner.verify_authored_source_validation(self.run, "SLICE-001", classification["classification_id"],
                                                    attempt["dispatch_id"], path)
        metadata.write_bytes(preimage)
        self.seal()

    def interrupted(self, stage):
        original_store, original_journal = owner._store_immutable, owner._append_journal
        def store(path, value, label):
            result = original_store(path, value, label)
            if (stage == "proof" and "authored-source-failures" in path.parts
                    or stage == "event" and "events" in path.parts):
                raise RuntimeError("Synthetic interruption after " + stage)
            return result
        def journal(*args, **kwargs):
            if stage == "control":
                raise RuntimeError("Synthetic interruption before journal")
            return original_journal(*args, **kwargs)
        with mock.patch.object(owner, "_store_immutable", side_effect=store), \
                mock.patch.object(owner, "_append_journal", side_effect=journal), self.assertRaises(RuntimeError):
            self.capture()
        event = self.capture()["event"]
        self.assertEqual(self.capture()["event"], event)
        classification, attempt = self.charge(event)
        self.assertEqual(self.charge(event)[1], attempt)
        self.assertEqual(owner._load_control(self.run, "SLICE-001")["feature_dispatches"], 3)
        self.assertEqual(len(list((owner._repair_root(self.run, "SLICE-001") / "authored-source-failures").glob("*.json"))), 1)
        self.assertEqual(owner.prepared_authored_source_authority(self.run, "SLICE-001", classification["classification_id"],
                                                                attempt["dispatch_id"])["dispatch_id"], attempt["dispatch_id"])

    def test_crash_after_proof_replays_once(self):
        self.interrupted("proof")

    def test_crash_after_event_replays_once(self):
        self.interrupted("event")

    def test_crash_after_control_repairs_journal_once(self):
        self.interrupted("control")


class AuthoredSourceAdapterTests(unittest.TestCase):
    def test_project_reader_error_remains_a_structured_denial(self):
        from project_specs_lib.contracts import ProjectSpecError
        with mock.patch.object(authored, "observation", side_effect=ProjectSpecError("SOURCE_BUNDLE_INVALID", "Unsafe input")):
            with self.assertRaises(owner.RepairControlError) as raised:
                owner._authored_source_call("observation", None, None)
        self.assertEqual(raised.exception.code, "SOURCE_BUNDLE_INVALID")


if __name__ == "__main__":
    unittest.main()
