"""Real-Git pending-draft accounting; native/check observations are explicit fixtures."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worktree/scripts"))
import repair_control as owner
import repair_pending_source as pending
import workflow_revision as revision
import workflow_execution as engine
from workflow_state import digest, read, write, atomic_bytes
from test_workflow_source_revision import SourceFixture
from test_repair_control import failure_payload


class PendingSourceTests(SourceFixture):
    def setUp(self):
        super().setUp()
        self.prepared = self.prepare()
        self.native = mock.patch("workflow_transition.runtime_session_identity", return_value=self.session)
        self.native.start()
        self.addCleanup(self.native.stop)
        self.draft_path = self.run / "context/rejected/design.md"
        content = b"# Private design\n\n" + b"Unchanged prose " * 12 + b"\n"
        atomic_bytes(self.draft_path, content)
        sha = hashlib.sha256(content).hexdigest()
        checker = Path(__file__).resolve().parents[2] / "sdlc-create-design/scripts/check_design_markdown.py"
        self.check_path = self.run / "evidence/design-check.json"
        write(self.check_path, {"schema": "fixture/checks-v1", "checks": [{
            "command": [sys.executable, "-B", str(checker), "--candidate", str(self.draft_path),
                        "--project-root", str(self.integration)], "exit_code": 1,
            "stdout": json.dumps({"schema": "sdlc/design-markdown-check-v1", "status": "FAIL",
                                  "candidate_sha256": sha, "violations": [{"line": 3, "rule": "MD013"}],
                                  "marker_line_exceptions": []}), "stderr": ""}]})
        self.observation_path = self.run / "context/draft-observation.json"
        write(self.observation_path, {"schema": pending.OBSERVATION,
            "candidate": {"reference": str(self.draft_path.relative_to(self.run)), "sha256": sha},
            "check": {"reference": str(self.check_path.relative_to(self.run)), "sha256": digest(read(self.check_path))},
            "check_index": 0})

    def payload(self, component="private-design-line-length"):
        value = failure_payload(proposed="VALIDATION_DEFECT", component=component,
            independent="Private Markdown line length is independent of the omitted source contract status.")
        for name in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            value.pop(name)
        return value

    def capture(self, payload=None, kind="draft-format", review=None):
        return owner.capture_pending_source_failure(self.run, "SLICE-001", payload or self.payload(),
            self.observation_path, kind=kind, helper_review=review)

    def dispatch_draft(self, event):
        classified = owner.classify_failure(self.run, "SLICE-001", event["event_id"])["classification"]
        self.assertEqual(classified["corrective_mode"], "revision_draft_repair")
        return owner.begin_remediation(self.run, "SLICE-001", classified["classification_id"], "localized",
            "Wrap only the frozen prose in a new private candidate.", "evidence/design-check.json")["attempt"]

    def test_count_restore_and_original_source_seal_remain_separate(self):
        before = owner._load_control(self.run, "SLICE-001")
        event = self.capture()["event"]
        attempt = self.dispatch_draft(event)
        self.assertEqual(attempt["ordinal"], 1)
        self.assertEqual(owner._load_control(self.run, "SLICE-001")["feature_dispatches"], before["feature_dispatches"] + 1)
        with self.assertRaises(engine.ExecutionError) as denied:
            revision.observe_pending_revision(self.run, "SLICE-001")
        self.assertIn("not active", str(denied.exception))
        self.assertEqual(self.capture()["event"], event)
        self.assertEqual(self.dispatch_draft(event), attempt)
        # Synthetic verification reference is a fixture; actual Markdown runs separately.
        done = owner.complete_remediation(self.run, "SLICE-001", attempt["dispatch_id"], "succeeded",
                                          "evidence/fixture-prose-wrap-pass.json")
        self.assertEqual(done["resumed_dispatch_id"], self.dispatch["dispatch_id"])
        self.assertEqual(revision.observe_pending_revision(self.run, "SLICE-001"), self.prepared)
        self.author(self.prepared)
        sealed = self.seal()
        self.assertEqual(sealed["revision_id"], self.dispatch["dispatch_id"])
        self.assertEqual(owner._load_event(self.run, "SLICE-001", event["event_id"]), event)
        self.assertEqual(self.capture()["event"], event)  # historical replay grants no new effect

    def test_actual_counted_helper_adoption_then_draft_charge_and_source_seal(self):
        import workflow_pending_source as helpers
        before = helpers._original_identities(self.run, "SLICE-001", self.prepared)
        after = copy.deepcopy(before)
        name = str(Path(helpers.__file__).resolve())
        after[name] = "f" * 64
        review = self.run / "context/pending-helper-review.json"
        write(review, {"schema": helpers.REVIEW, "revision_id": self.prepared["revision_id"],
            "prepare_sha256": self.prepared["sha256"], "previous_adoption_sha256": None,
            "files": {name: {"before": before[name], "after": after[name]}},
            "code_review": "passed", "security_review": "passed",
            "checks": [{"command": "Synthetic reviewed identity delta", "outcome": "passed"}]})
        original_prepare = (revision._directory(self.run, "SLICE-001", self.prepared["revision_id"], "source")
                            / "prepare.json").read_bytes()
        with mock.patch("workflow_impact._identity_files", return_value=after):
            event = self.capture(self.payload("pending-draft-owner-gap"), kind="owner-gap", review=review)["event"]
            classification = owner.classify_failure(self.run, "SLICE-001", event["event_id"])["classification"]
            self.assertEqual(classification["corrective_mode"], "pending_source_owner_repair")
            attempt = owner.begin_remediation(self.run, "SLICE-001", classification["classification_id"], "localized",
                "Qualify reviewed pending helper adoption.", "evidence/pending-helper-regression.json")["attempt"]
            adoption = helpers.adopt_pending_source_helpers(self.run, "SLICE-001", classification["classification_id"],
                                                            attempt["dispatch_id"], self.session)
            self.assertEqual(helpers.adopt_pending_source_helpers(self.run, "SLICE-001", classification["classification_id"],
                                                                  attempt["dispatch_id"], self.session), adoption)
            with self.assertRaises(engine.ExecutionError):
                revision.observe_pending_revision(self.run, "SLICE-001")
            owner.complete_remediation(self.run, "SLICE-001", attempt["dispatch_id"], "succeeded",
                                       "evidence/fixture-installed-owner-proof.json")
            draft_event = self.capture()["event"]
            draft_attempt = self.dispatch_draft(draft_event)
            owner.complete_remediation(self.run, "SLICE-001", draft_attempt["dispatch_id"], "succeeded",
                                       "evidence/fixture-draft-wrap-proof.json")
            self.assertEqual(owner._load_control(self.run, "SLICE-001")["feature_dispatches"], 4)
            self.assertEqual(revision.observe_pending_revision(self.run, "SLICE-001"), self.prepared)
            self.author(self.prepared)
            sealed = self.seal()
            self.assertEqual(self.seal(), sealed)
        self.assertEqual((revision._directory(self.run, "SLICE-001", self.prepared["revision_id"], "source")
                          / "prepare.json").read_bytes(), original_prepare)

    def test_unknown_oversized_alias_and_nonformat_checks_publish_nothing(self):
        before = {str(p.relative_to(self.run)): p.read_bytes() for p in self.run.rglob("*.json")}
        for payload in ({**self.payload(), "ignored": "sentinel"},
                        {**self.payload(), "observed": " " * 65536 + "observation"},
                        {**self.payload(), "execution_lifecycle": "unprepared"},
                        {**self.payload(), "pending_source": {"kind": "draft-format", "sha256": "0" * 64}}):
            with self.subTest(keys=list(payload)), self.assertRaises(owner.RepairControlError):
                self.capture(payload)
        self.assertEqual(before, {str(p.relative_to(self.run)): p.read_bytes() for p in self.run.rglob("*.json")})
        check = read(self.check_path)
        changed = copy.deepcopy(check)
        parsed = json.loads(changed["checks"][0]["stdout"])
        parsed["violations"][0]["rule"] = "MD033"
        changed["checks"][0]["stdout"] = json.dumps(parsed)
        write(self.check_path, changed)
        declared = read(self.observation_path)
        declared["check"]["sha256"] = digest(changed)
        write(self.observation_path, declared)
        with self.assertRaises(owner.RepairControlError):
            self.capture()
        self.assertEqual(owner._load_control(self.run, "SLICE-001")["feature_dispatches"], 2)

    def test_retained_draft_or_check_drift_denies_classification_and_dispatch(self):
        event = self.capture()["event"]
        original = self.draft_path.read_bytes()
        atomic_bytes(self.draft_path, original + b"\nchanged\n")
        with self.assertRaises(owner.RepairControlError):
            owner.classify_failure(self.run, "SLICE-001", event["event_id"])
        atomic_bytes(self.draft_path, original)
        classified = owner.classify_failure(self.run, "SLICE-001", event["event_id"])["classification"]
        check = read(self.check_path)
        check["checks"][0]["exit_code"] = 0
        write(self.check_path, check)
        with self.assertRaises(owner.RepairControlError):
            owner.begin_remediation(self.run, "SLICE-001", classified["classification_id"], "localized",
                "Changed checks cannot authorize repair.", "evidence/changed-check.json")

    def test_capture_time_checker_drift_denies_live_authority_but_not_history(self):
        from project_specs_lib import source_bundle
        original = source_bundle.read_source
        def changed(root, relative, *args, **kwargs):
            value = original(root, relative, *args, **kwargs)
            return value + b"\n# changed checker\n" if relative == "sdlc-create-design/scripts/check_design_markdown.py" else value
        event = self.capture()["event"]
        with mock.patch.object(source_bundle, "read_source", side_effect=changed):
            self.assertEqual(owner._load_event(self.run, "SLICE-001", event["event_id"]), event)
            with self.assertRaises(owner.RepairControlError):
                owner.classify_failure(self.run, "SLICE-001", event["event_id"])
        classification = owner.classify_failure(self.run, "SLICE-001", event["event_id"])["classification"]
        with mock.patch.object(source_bundle, "read_source", side_effect=changed):
            with self.assertRaises(owner.RepairControlError):
                owner.begin_remediation(self.run, "SLICE-001", classification["classification_id"], "localized",
                    "Reject changed original checker.", "evidence/checker-drift.json")

    def test_generic_capture_cannot_claim_pending_lifecycle(self):
        event = self.capture()["event"]
        with self.assertRaisesRegex(owner.RepairControlError, "typed capture"):
            owner.record_failure_event(self.run, event)
        raw = {key: value for key, value in event.items() if key != "pending_source"}
        with self.assertRaisesRegex(owner.RepairControlError, "typed capture"):
            owner.record_failure_event(self.run, raw)
        with self.assertRaises(owner.RepairControlError):
            self.capture(self.payload("unrelated-third-cause"))

    def test_crash_after_proof_replays_once(self):
        self.crash("proof")

    def test_crash_after_event_replays_once(self):
        self.crash("control")

    def test_crash_after_control_before_journal_replays_once(self):
        self.crash("journal")

    def crash(self, boundary):
        store, write_json, journal = owner._store_immutable, owner._write_json_atomic, owner._append_journal
        def after_proof(path, value, label):
            result = store(path, value, label)
            if label == "pending source failure proof":
                raise OSError("synthetic interruption after proof")
            return result
        def before_control(path, value):
            if path == owner._control_path(self.run, "SLICE-001"):
                raise OSError("synthetic interruption before control")
            return write_json(path, value)
        def before_journal(run, execution, action, *args, **kwargs):
            if action == "failure-recorded":
                raise OSError("synthetic interruption before journal")
            return journal(run, execution, action, *args, **kwargs)
        name, effect = {"proof": ("_store_immutable", after_proof),
                        "control": ("_write_json_atomic", before_control),
                        "journal": ("_append_journal", before_journal)}[boundary]
        with mock.patch.object(owner, name, side_effect=effect), self.assertRaises(owner.RepairControlError):
            self.capture()
        result = self.capture()
        self.assertEqual(self.capture()["control"], result["control"])
        self.assertEqual(result["control"]["feature_dispatches"], 2)
        rows = [json.loads(line) for line in owner._journal_path(self.run, "SLICE-001").read_text().splitlines()]
        self.assertEqual(sum(row.get("event") == "failure-recorded" and row.get("event_id") == result["event"]["event_id"]
                             for row in rows), 1)
        self.dispatch_draft(result["event"])
        self.assertEqual(owner._load_control(self.run, "SLICE-001")["feature_dispatches"], 3)


if __name__ == "__main__":
    unittest.main()
