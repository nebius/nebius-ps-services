"""Real-Git pending-source proof; classifier authorization seams are explicit."""

import copy
from pathlib import Path
from unittest import mock

import workflow_execution as engine
import workflow_pending_source as pending
import workflow_revision as revision
from test_workflow_source_revision import SourceFixture
from workflow_state import WorkflowError, digest, read, write


class PendingSourceTests(SourceFixture):
    def setUp(self):
        super().setUp()
        self.prepared = self.prepare()
        self.directory = revision._directory(self.run, "SLICE-001", self.prepared["revision_id"], "source")
        self.prepare_bytes = (self.directory / "prepare.json").read_bytes()
        self.control = self.repair._control_path(self.run, "SLICE-001").read_bytes()
        self.before = pending._original_identities(self.run, "SLICE-001", self.prepared)
        self.after = copy.deepcopy(self.before)
        self.changed = str(Path(pending.__file__).resolve())
        self.after[self.changed] = "f" * 64
        self.review = self.run / "context/pending-helper-review.json"
        write(self.review, {"schema": pending.REVIEW, "revision_id": self.prepared["revision_id"],
            "prepare_sha256": self.prepared["sha256"], "previous_adoption_sha256": None,
            "files": {self.changed: {"before": self.before[self.changed], "after": "f" * 64}},
            "code_review": "passed", "security_review": "passed",
            "checks": [{"command": "Synthetic helper identity fixture", "outcome": "passed"}]})

    def observe(self, **kwargs):
        return pending.pending_source_context(self.run, "SLICE-001", self.session, **kwargs)

    def authority(self, proof):
        # The classifier's real typed charge/lineage is qualified in its owning suite.
        return mock.patch.object(self.repair, "prepared_pending_source_authority", create=True,
            return_value={"event_id": "a" * 64, "classification_id": "b" * 64,
                          "dispatch_id": "c" * 64, "pending_source_context": proof})

    def adopt(self):
        return pending.adopt_pending_source_helpers(self.run, "SLICE-001", "b" * 64, "c" * 64, self.session)

    def preserved(self):
        self.assertEqual((self.directory / "prepare.json").read_bytes(), self.prepare_bytes)
        self.assertEqual(self.repair._control_path(self.run, "SLICE-001").read_bytes(), self.control)
        self.assertEqual(read(self.run / "objective-impact/execution/SLICE-001.json")["sha256"], self.basis)

    def test_plain_observation_is_read_only_and_rejects_foreign_dirty_or_active_state(self):
        proof = self.observe()
        self.assertEqual(proof["helper_delta"], {})
        self.assertEqual(proof["prepare_sha256"], self.prepared["sha256"])
        self.assertEqual(self.observe(admitted=proof), proof)
        self.preserved()
        self.assertFalse((self.directory / "helper-adoptions").exists())
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            pending.pending_source_context(self.run, "SLICE-001", "foreign-session")
        contract = self.integration / "docs/contracts/contract.json"
        original = contract.read_bytes()
        contract.write_bytes(original + b"\n")
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            self.observe()
        contract.write_bytes(original)
        wave_path = engine.wave_path(self.run, "SLICE-001", self.prepared["wave_id"])
        wave = read(wave_path)
        write(wave_path, {**wave, "active_task_ids": ["TASK-001"]})
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            self.observe()
        write(wave_path, wave)
        self.assertEqual(self.observe(), proof)

    def test_reviewed_drift_adopts_once_then_normal_source_seal_preserves_prepare(self):
        with mock.patch("workflow_impact._identity_files", return_value=self.after):
            with self.assertRaises((WorkflowError, engine.ExecutionError)):
                revision.observe_pending_revision(self.run, "SLICE-001")
            proof = self.observe(helper_review=self.review)
            self.assertTrue(proof["helper_delta"])
            self.preserved()
            with self.authority(proof):
                receipt = self.adopt()
                self.assertEqual(self.adopt(), receipt)
                self.assertEqual(self.observe(helper_review=self.review, admitted=proof), proof)
                self.assertEqual(revision.observe_pending_revision(self.run, "SLICE-001"), self.prepared)
                self.preserved()
                self.author(self.prepared)
                with self.assertRaises((WorkflowError, engine.ExecutionError)):
                    self.observe()
                sealed = self.seal()
                self.assertEqual(self.seal(), sealed)
                self.assertNotEqual(sealed["head"], self.parent)
                self.preserved()

    def test_missing_counted_authority_and_nonhelper_or_deleted_delta_deny(self):
        with mock.patch("workflow_impact._identity_files", return_value=self.after):
            self.observe(helper_review=self.review)
            with mock.patch.object(self.repair, "prepared_pending_source_authority", create=True,
                                   side_effect=self.repair.RepairControlError(
                                       "REPAIR_NOT_AUTHORIZED", "No active counted owner")):
                with self.assertRaises(engine.ExecutionError) as denied:
                    self.adopt()
                self.assertEqual(denied.exception.code, "REPAIR_NOT_AUTHORIZED")
            self.assertFalse((self.directory / "helper-adoptions").exists())
        for changed in ({**self.after, str(self.integration / "AGENTS.md"): "d" * 64},
                        {key: value for key, value in self.before.items() if key != self.changed}):
            with mock.patch("workflow_impact._identity_files", return_value=changed):
                with self.assertRaises((WorkflowError, engine.ExecutionError)):
                    self.observe(helper_review=self.review)
        self.preserved()

    def test_inventory_and_review_tampering_deny_without_state_effects(self):
        with mock.patch("workflow_impact._identity_files", return_value=self.after):
            proof = self.observe(helper_review=self.review)
            with self.authority(proof):
                self.adopt()
                path = self.directory / "helper-adoptions/0001.json"
                original = path.read_bytes()
                receipt = read(path)
                receipt["context"]["retained_sha256"] = "0" * 64
                receipt["sha256"] = digest({key: value for key, value in receipt.items() if key != "sha256"})
                write(path, receipt)
                with self.assertRaises((WorkflowError, engine.ExecutionError)):
                    revision.observe_pending_revision(self.run, "SLICE-001")
                path.write_bytes(original)
                path.rename(path.with_name("0002.json"))
                with self.assertRaises((WorkflowError, engine.ExecutionError)):
                    self.observe()
                path.with_name("0002.json").rename(path)
                before = self.review.read_bytes()
                review = read(self.review)
                review["checks"][0]["command"] = "Changed review"
                write(self.review, review)
                with self.assertRaises((WorkflowError, engine.ExecutionError)):
                    self.observe()
                self.review.write_bytes(before)
                self.assertEqual(revision.observe_pending_revision(self.run, "SLICE-001"), self.prepared)
                self.preserved()

    def test_crash_after_immutable_write_replays_without_duplicate(self):
        with mock.patch("workflow_impact._identity_files", return_value=self.after):
            proof = self.observe(helper_review=self.review)
            original = revision._save

            def interrupted(path, value):
                result = original(path, value)
                if value.get("schema") == pending.ADOPTION:
                    raise RuntimeError("Synthetic post-write interruption")
                return result

            with self.authority(proof):
                with mock.patch.object(revision, "_save", side_effect=interrupted), self.assertRaises(RuntimeError):
                    self.adopt()
                receipt = self.adopt()
                self.assertEqual(receipt["ordinal"], 1)
                self.assertEqual(len(list((self.directory / "helper-adoptions").iterdir())), 1)
                self.assertEqual(self.observe(helper_review=self.review, admitted=proof), proof)
                self.preserved()

    def test_source_commit_intent_and_changed_prepared_authority_deny(self):
        write(self.directory / "commit.json", {"schema": "synthetic-partial-intent"})
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            self.observe()
        (self.directory / "commit.json").unlink()
        malformed = {**self.prepared, "helper_adoption": []}
        malformed["sha256"] = digest({key: value for key, value in malformed.items() if key != "sha256"})
        write(self.directory / "prepare.json", malformed)
        with self.assertRaises(WorkflowError):
            self.observe()
        (self.directory / "prepare.json").write_bytes(self.prepare_bytes)
        prepared = copy.deepcopy(self.prepared)
        prepared["authority"]["integration_commit"] = "a" * 40
        prepared["sha256"] = digest({key: value for key, value in prepared.items() if key != "sha256"})
        write(self.directory / "prepare.json", prepared)
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            self.observe()
        (self.directory / "prepare.json").write_bytes(self.prepare_bytes)
        self.observe()
        self.preserved()
