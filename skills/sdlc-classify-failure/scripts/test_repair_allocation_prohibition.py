"""Bounded scheduling negatives; synthetic repair facts, no task authority."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worktree/scripts"))
import repair_control as repair
import repair_prerequisite_work as owner
import test_repair_control as fixtures
from workflow_state import read, write


class AllocationProhibitionTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.RepairControlTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.tearDown)
        self.run = self.fixture.run_dir
        legacy = fixtures.repair_control
        event = self.fixture.record_event(fixtures.failure_payload())
        classification = self.fixture.classify(event)
        dispatched = legacy.begin_remediation(self.run, "FEAT-001", classification["classification_id"],
            "localized", "Repair the explicit synthetic defect.", "evidence/fixture-repair.json")
        legacy.complete_remediation(self.run, "FEAT-001", dispatched["attempt"]["dispatch_id"],
                                    "succeeded", "evidence/fixture-verification.json")
        self.path = repair._control_path(self.run, "FEAT-001")
        self.control = read(self.path)
        self.cursor = self.control["revalidation"]

    def probe(self, **kwargs):
        return owner.allocation_prohibition(self.run, "FEAT-001", "WAVE-002", **kwargs)

    def test_pending_cursor_proves_only_allocation_prohibition_without_effects(self):
        before = {path: path.read_bytes() for path in self.run.rglob("*") if path.is_file()}
        with mock.patch("subprocess.run", side_effect=AssertionError("no subprocess")), \
                mock.patch("workflow_state.lock", side_effect=AssertionError("no lock")), \
                mock.patch.object(repair, "_load_control", side_effect=AssertionError("no broad owner read")):
            value = self.probe()
        self.assertEqual(value["schema"], "agentic-sdlc/allocation-prohibition-v1")
        self.assertEqual(value["cursor_id"], self.cursor["cursor_id"])
        self.assertEqual(value["cursor_position"], 0)
        self.assertEqual(value["reason"], "pending_revalidation_without_prerequisite_work")
        self.assertEqual(before, {path: path.read_bytes() for path in self.run.rglob("*") if path.is_file()})

    def test_progressed_ordinary_cursor_and_tampered_prefix(self):
        payload = fixtures.revalidation_payload(self.run, self.cursor["required"][0]["surface"], 1)
        record = repair._build_revalidation_evidence(payload, self.control)
        path = repair._revalidation_path(self.run, "FEAT-001", record["revalidation_id"])
        write(path, record)
        changed = read(self.path)
        changed["revalidation"].update(cursor=1, completed_revalidation_ids=[record["revalidation_id"]],
                                       integration_commit=record["integration_commit"])
        write(self.path, changed)
        self.assertEqual(self.probe()["cursor_position"], 1)
        write(path, {**record, "surface": "commit"})
        self.assertIsNone(self.probe())

    def test_unknown_stale_missing_and_extended_authority_is_unskippable(self):
        mutations = [
            lambda c: c.update(status="active"),
            lambda c: c.update(current_classification_id="f" * 64),
            lambda c: c.update(suspended_repairs=["f" * 64]),
            lambda c: c["revalidation"].update(cursor_id="f" * 64),
            lambda c: c["revalidation"].update(helper_continuation={}),
            lambda c: c["revalidation"].update(source_continuation={}),
            lambda c: c["revalidation"].update(retained_prefix=[]),
            lambda c: c["active_blocker"]["attempts"][-1].update(result="failed_same_blocker"),
            lambda c: c["invalidations"].pop(),
        ]
        for mutate in mutations:
            changed = read(self.path)
            mutate(changed)
            write(self.path, changed)
            with self.subTest(mutation=repr(mutate)):
                self.assertIsNone(self.probe())
            write(self.path, self.control)
        completion = self.run / "repairs/FEAT-001/completions" / (self.cursor["repair_dispatch_id"] + ".json")
        previous = read(completion)
        for malformed in ({**previous, "result": "failed_same_blocker"}, {"schema": "unknown"}):
            write(completion, malformed)
            self.assertIsNone(self.probe())
        completion.unlink()
        self.assertIsNone(self.probe())

    def test_prerequisite_scope_never_turns_a_hint_into_eligibility(self):
        for observed, forbidden in (
            ({"status": "active", "waves": {"WAVE-002": ["TASK-001"]}, "receipt_sha256": "a" * 64}, False),
            ({"status": "active", "waves": {"WAVE-001": ["TASK-001"]}, "receipt_sha256": "a" * 64}, True),
            ({"status": "completed", "waves": {"WAVE-002": ["TASK-001"]}, "receipt_sha256": "a" * 64}, True),
        ):
            with self.subTest(observed=observed), mock.patch.object(owner, "observe", return_value=observed):
                self.assertEqual(self.probe() is not None, forbidden)
        with mock.patch.object(owner, "observe", side_effect=repair.RepairControlError("PREREQUISITE_WORK_INVALID", "partial")):
            self.assertIsNone(self.probe())
        with mock.patch.object(owner, "observe", side_effect=RuntimeError("programmer error")):
            with self.assertRaises(RuntimeError):
                self.probe()

    def test_callback_tracks_authority_change_without_owner_locks(self):
        from workflow_dispatch_status import Snapshot
        from workflow_state import WorkflowError
        snapshot = Snapshot()
        self.assertIsNotNone(self.probe(read_record=snapshot.get))
        write(self.path, {**self.control, "status": "active"})
        with self.assertRaises(WorkflowError):
            snapshot.verify()

    def test_each_immutable_authority_and_partial_publication_is_unskippable(self):
        repair_root = self.run / "repairs/FEAT-001"
        for directory, identity in (("events", self.control["current_event_id"]),
                                    ("classifications", self.control["current_classification_id"]),
                                    ("dispatches", self.cursor["repair_dispatch_id"])):
            path = repair_root / directory / (identity + ".json")
            original = path.read_bytes()
            with self.subTest(directory=directory):
                write(path, {**read(path), "event_id": "f" * 64})
                self.assertIsNone(self.probe())
                path.write_bytes(original)
                path.unlink()
                self.assertIsNone(self.probe())
                path.write_bytes(original)
                path.chmod(0o600)
        prepare = repair_root / "prerequisite-work/prepare.json"
        write(prepare, {"schema": owner.SCHEMA, "sha256": "f" * 64})
        self.assertIsNone(self.probe())
        prepare.unlink()
        self.assertIsNotNone(self.probe())

    def test_real_diagnosis_and_inherited_obligations_are_authenticated(self):
        legacy = fixtures.repair_control
        payload = fixtures.failure_payload()
        payload.update(observed="A different explicit fixture mismatch.", cause_status="unknown",
                       proposed_classification=None)
        event = self.fixture.record_event(payload)
        diagnosis = self.fixture.record_localized(event)
        classification = self.fixture.classify(event, diagnosis)
        dispatched = legacy.begin_remediation(self.run, "FEAT-001", classification["classification_id"],
            "localized", "Repair the diagnosed fixture defect.", "evidence/fixture-second-repair.json")
        legacy.complete_remediation(self.run, "FEAT-001", dispatched["attempt"]["dispatch_id"],
                                    "succeeded", "evidence/fixture-second-verification.json")
        self.assertIsNotNone(self.probe())
        current = read(self.path)
        self.assertTrue(classification["inherited_invalidations"])
        diagnosis = self.run / "repairs/FEAT-001/diagnoses" / (current["current_diagnosis_id"] + ".json")
        write(diagnosis, {**read(diagnosis), "blocker_key": "changed"})
        self.assertIsNone(self.probe())

    def test_malformed_or_unbounded_historical_pointers_cannot_prove_prohibition(self):
        for pointers in ([], {"not-a-digest": "not-a-digest"},
                         {f"{number:064x}": "a" * 64 for number in range(owner.MAX_TASKS + 1)}):
            with self.subTest(pointers_type=type(pointers).__name__, count=len(pointers)):
                write(self.path, {**self.control, "resumptions": pointers})
                self.assertIsNone(self.probe())


if __name__ == "__main__":
    unittest.main()
