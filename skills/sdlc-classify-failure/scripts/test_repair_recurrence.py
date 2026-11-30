"""Real Git recurrence seams; native identities/termination are explicit fixtures."""
import copy
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worktree/scripts"))
import repair_control as owner
import repair_recurrence as recurrence
import workflow_execution as engine
import workflow_impact as impact
import workflow_support_revision as support
from workflow_state import digest, read, write
from test_repair_control import failure_payload, validation_diagnosis
import test_workflow_support_revision as revisions


class RecurrenceTests(unittest.TestCase):
    def fixture(self, parent_kind="VALIDATION_DEFECT", explicit_time=None):
        case = revisions.SupportRevisionTests()
        self.addCleanup(case.doCleanups)
        fx = case.fixture()
        f, assignment, receipt, _, helper_review, original, _ = fx
        session = mock.patch("workflow_transition.runtime_session_identity", return_value=f.session)
        session.start()
        self.addCleanup(session.stop)
        if explicit_time is not None:
            # Seed an explicitly admitted time policy in this disposable fixture;
            # the live owner has no implicit deadline or budget reset.
            control = owner._load_control(f.run_dir, "FEAT-001")
            control["active_blocker"]["time_limit_seconds"] = explicit_time
            control["active_blocker"]["active_seconds"] = 100
            owner._write_json_atomic(owner._control_path(f.run_dir, "FEAT-001"), control)
        old = read(f.run_dir / "bases/FEAT-001" / (assignment["basis_sha256"] + ".json"))
        payload = failure_payload(proposed=parent_kind, component="independent-projection",
            independent="The report projection cause is independent of the original formatting cause.")
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            payload.pop(key)
        with mock.patch.object(impact, "_identity_files", return_value=old["identities"]):
            parent_event = owner.capture_worker_failure(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001",
                read(receipt)["receipt_sha256"], payload)["event"]
            parent_class = owner.classify_failure(f.run_dir, "FEAT-001", parent_event["event_id"])["classification"]
            parent = owner.begin_remediation(f.run_dir, "FEAT-001", parent_class["classification_id"], "localized",
                "Preserve bounded diagnostic report projection.", "evidence/report-projection.json")["attempt"]
        control = owner._load_control(f.run_dir, "FEAT-001")
        causal = {"same_cause": "The same fixture template generated both unformatted files.",
                  "independence": "Formatting cannot change the separate report projection cause."}
        write(f.run_dir / "evidence/recurrence-cause.json", causal)
        review = {"schema": recurrence.REVIEW, "execution_id": "FEAT-001",
                  "ancestor_suspension_id": control["suspended_repairs"][0],
                  "ancestor_event_id": original["event_id"], "ancestor_dispatch_id": original["dispatch_id"],
                  "parent_event_id": parent_event["event_id"], "parent_classification_id": parent_class["classification_id"],
                  "parent_dispatch_id": parent["dispatch_id"], "worker_result_receipt_sha256": read(receipt)["receipt_sha256"],
                  "candidate_sha256": digest(support._candidate(engine._load_coordinator(f.run_dir, "FEAT-001"), assignment)),
                  "causal_evidence": [{"reference": "evidence/recurrence-cause.json", "sha256": digest(causal)}],
                  "same_cause_evidence": causal["same_cause"], "independent_parent_evidence": causal["independence"],
                  "helper_review_reference": str(helper_review.relative_to(f.run_dir))}
        path = f.run_dir / "context/recurrence-review.json"
        write(path, review)
        payload = failure_payload(proposed="VALIDATION_DEFECT", operation="format-second-package")
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            payload.pop(key)
        return fx, path, payload, control, parent

    def capture(self, setup):
        fx, path, payload, _, _ = setup
        f, _, receipt, *_ = fx
        return owner.capture_suspended_recurrence(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001",
            read(receipt)["receipt_sha256"], payload, path)

    def dispatch(self, setup, event):
        run = setup[0][0].run_dir
        diagnosis = owner.record_diagnosis(run, validation_diagnosis(event))["diagnosis"]
        classification = owner.classify_failure(run, "FEAT-001", event["event_id"], diagnosis["diagnosis_id"])["classification"]
        return owner.begin_remediation(run, "FEAT-001", classification["classification_id"], "localized",
            "Format the independently observed second package from the same scaffold.",
            "evidence/recurrence-cause.json", active_seconds_delta=7)

    def test_exact_seam_counts_original_issue_and_restores_every_pending_parent(self):
        setup = self.fixture()
        fx, _, _, before, parent = setup
        f, assignment, receipt, _, _, original, _ = fx
        selected = engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        original_bytes = selected.read_bytes(), receipt.read_bytes()
        result = self.capture(setup)
        event = result["event"]
        self.assertEqual(event["blocker_key"], original["blocker_key"])
        self.assertEqual(event["operation"], "format-second-package")
        self.assertEqual(result["control"]["suspended_repairs"][:-1], before["suspended_repairs"])
        self.assertEqual(result["control"]["active_blocker"]["total_attempts"], 1)
        self.assertEqual(self.capture(setup)["event"], event)
        classification = owner.classify_failure(f.run_dir, "FEAT-001", event["event_id"])["classification"]
        with self.assertRaisesRegex(owner.RepairControlError, "new diagnosis"):
            owner.begin_remediation(f.run_dir, "FEAT-001", classification["classification_id"], "localized",
                                    "Fresh repair without diagnosis is denied.", "evidence/fresh.json")
        dispatched = self.dispatch(setup, event)
        self.assertEqual(dispatched["attempt"]["ordinal"], 2)
        self.assertEqual(dispatched["control"]["feature_dispatches"], 3)
        self.assertEqual(self.dispatch(setup, event)["attempt"], dispatched["attempt"])
        self.assertEqual((selected.read_bytes(), receipt.read_bytes()), original_bytes)
        with self.assertRaises(engine.ExecutionError):
            engine._assert_current_assignment(f.run_dir, "FEAT-001", engine._load_coordinator(f.run_dir, "FEAT-001"), assignment)
        # Synthetic cause-completion evidence tests the owner state machine, not
        # product acceptance. Full integration remains independently required.
        done = owner.complete_remediation(f.run_dir, "FEAT-001", dispatched["attempt"]["dispatch_id"],
                                          "succeeded", "evidence/synthetic-format-check.json", 3)
        self.assertEqual(done["control"]["current_event_id"], parent["event_id"])
        self.assertEqual(done["control"]["suspended_repairs"], before["suspended_repairs"])
        restored = owner.complete_remediation(f.run_dir, "FEAT-001", parent["dispatch_id"],
                                              "succeeded", "evidence/synthetic-client-check.json")
        self.assertEqual(restored["control"]["current_event_id"], original["event_id"])
        self.assertEqual(restored["control"]["active_blocker"]["total_attempts"], 2)
        self.assertEqual(restored["control"]["active_blocker"]["active_seconds"], 10)
        self.assertIsNone(restored["control"]["active_blocker"]["attempts"][0]["result"])
        self.assertEqual(self.capture(setup)["control"], restored["control"])
        self.assertTrue(all(row in restored["control"]["invalidations"] for row in dispatched["control"]["invalidations"]))

    def test_exact_recurrence_dispatch_feeds_normal_reviewed_helper_recovery(self):
        setup = self.fixture()
        fx = setup[0]
        f, assignment, receipt, termination, helper_review, _, _ = fx
        event = self.capture(setup)["event"]
        attempt = self.dispatch(setup, event)["attempt"]
        from workflow_objectives import session_hash
        result = support.authorize(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", helper_review,
            termination, session_hash("fresh-recurrence-worker"), f.session)
        self.assertIn("launch", result)
        self.assertNotEqual(result["basis_sha256"], assignment["basis_sha256"])
        self.assertEqual(owner._load_event(f.run_dir, "FEAT-001", event["event_id"]), event)
        authority = owner.worker_recovery_authority(f.run_dir, "FEAT-001", read(receipt)["receipt_sha256"], assignment["base_head"])
        self.assertEqual(authority["dispatch_id"], attempt["dispatch_id"])

    def test_wider_parent_invalidations_remain_blocking(self):
        setup = self.fixture(parent_kind="IMPLEMENTATION_DEFECT")
        f = setup[0][0]
        dispatched = self.dispatch(setup, self.capture(setup)["event"])
        owner.complete_remediation(f.run_dir, "FEAT-001", dispatched["attempt"]["dispatch_id"],
                                    "succeeded", "evidence/synthetic-format-check.json")
        # An IMPLEMENTATION_DEFECT parent invalidates a source surface, so
        # completing it requires a sealed source-revision continuation proof;
        # without one the broader obligation stays blocking.
        with self.assertRaisesRegex(owner.RepairControlError,
                                    "broader obligations lack an exact sealed revision continuation"):
            owner.complete_remediation(f.run_dir, "FEAT-001", setup[4]["dispatch_id"],
                                        "succeeded", "evidence/synthetic-projection-check.json")

    def test_explicit_time_and_diagnostic_charge_survive_child_and_ancestor_restoration(self):
        setup = self.fixture(explicit_time=300)
        f = setup[0][0]
        result = self.capture(setup)
        self.assertEqual(result["control"]["active_blocker"]["active_seconds"], 100)
        self.assertEqual(result["control"]["active_blocker"]["time_limit_seconds"], 300)
        dispatched = self.dispatch(setup, result["event"])
        owner.complete_remediation(f.run_dir, "FEAT-001", dispatched["attempt"]["dispatch_id"],
                                   "succeeded", "evidence/synthetic-format-check.json", 3)
        restored = owner.complete_remediation(f.run_dir, "FEAT-001", setup[4]["dispatch_id"],
                                              "succeeded", "evidence/synthetic-projection-check.json")
        self.assertEqual(restored["control"]["active_blocker"]["time_limit_seconds"], 300)
        self.assertEqual(restored["control"]["active_blocker"]["active_seconds"], 110)
        self.assertEqual(restored["control"]["active_blocker"]["total_attempts"], 2)

    def test_tenth_lifetime_attempt_queues_same_issue_and_preserves_open_contexts(self):
        setup = self.fixture()
        f = setup[0][0]
        event = self.capture(setup)["event"]
        chain = owner._load_control(f.run_dir, "FEAT-001")["suspended_repairs"]
        for ordinal in range(2, 11):
            diagnostic = validation_diagnosis(event)
            diagnostic["causal_chain"] = [f"Observed remaining formatting extent {ordinal}."]
            diagnostic["evidence_references"] = [f"evidence/extent-{ordinal}.json"]
            diagnosis = owner.record_diagnosis(f.run_dir, diagnostic)["diagnosis"]
            classified = owner.classify_failure(f.run_dir, "FEAT-001", event["event_id"], diagnosis["diagnosis_id"])["classification"]
            attempt = owner.begin_remediation(f.run_dir, "FEAT-001", classified["classification_id"], "localized",
                f"Repair proven remaining extent {ordinal}.", f"evidence/extent-{ordinal}.json")["attempt"]
            self.assertEqual(attempt["ordinal"], ordinal)
            failed = owner.complete_remediation(f.run_dir, "FEAT-001", attempt["dispatch_id"],
                "failed_same_blocker", f"Synthetic original format check still fails at extent {ordinal}.")
            self.assertEqual(failed["control"]["suspended_repairs"], chain)
        self.assertEqual(failed["control"]["status"], "exhausted")
        queued = owner._continuation().issues(f.run_dir)
        self.assertEqual(len(queued), 1)
        self.assertEqual(queued[0]["blocker_key"], event["blocker_key"])
        self.assertEqual(queued[0]["attempts"], 10)
        before = owner._control_path(f.run_dir, "FEAT-001").read_bytes()
        with self.assertRaises(owner.RepairControlError):
            owner.begin_remediation(f.run_dir, "FEAT-001", classified["classification_id"], "localized",
                "An eleventh repair cannot renew this issue.", "evidence/eleventh.json")
        self.assertEqual(owner._issue_count(f.run_dir, "FEAT-001", event["blocker_key"]), 10)
        self.assertEqual(owner._control_path(f.run_dir, "FEAT-001").read_bytes(), before)

    def test_depth_ceiling_denies_recurrence_without_reordering_ancestors(self):
        setup = self.fixture()
        f, assignment, receipt, *_ = setup[0]
        old = read(f.run_dir / "bases/FEAT-001" / (assignment["basis_sha256"] + ".json"))
        with mock.patch.object(impact, "_identity_files", return_value=old["identities"]):
            for index in range(owner.MAX_SUSPENDED_REPAIRS - 1):
                payload = failure_payload(proposed="VALIDATION_DEFECT", component=f"independent-owner-{index}",
                    independent="This observed validator cause is separate from every retained parent.")
                for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
                    payload.pop(key)
                event = owner.capture_worker_failure(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001",
                    read(receipt)["receipt_sha256"], payload)["event"]
                classification = owner.classify_failure(f.run_dir, "FEAT-001", event["event_id"])["classification"]
                attempt = owner.begin_remediation(f.run_dir, "FEAT-001", classification["classification_id"], "localized",
                    f"Repair distinct validator {index}.", f"evidence/distinct-{index}.json")["attempt"]
        review = read(setup[1])
        review.update(parent_event_id=event["event_id"], parent_classification_id=classification["classification_id"],
                      parent_dispatch_id=attempt["dispatch_id"])
        write(setup[1], review)
        before = owner._control_path(f.run_dir, "FEAT-001").read_bytes()
        with self.assertRaisesRegex(owner.RepairControlError, "depth exhausted"):
            self.capture(setup)
        self.assertEqual(owner._control_path(f.run_dir, "FEAT-001").read_bytes(), before)

    def test_review_alias_foreign_ancestor_and_missing_evidence_deny_without_event_effects(self):
        setup = self.fixture()
        f = setup[0][0]
        review = read(setup[1])
        before = owner._load_control(f.run_dir, "FEAT-001")
        events = list((f.run_dir / "repairs/FEAT-001/events").glob("*.json"))
        for key, value in (("ancestor_suspension_id", "f" * 64), ("ancestor_event_id", "f" * 64),
                           ("ancestor_dispatch_id", "f" * 64), ("parent_dispatch_id", "f" * 64),
                           ("candidate_sha256", "f" * 64), ("execution_id", "FEAT-002"),
                           ("causal_evidence", []), ("helper_review_reference", None)):
            with self.subTest(key=key):
                write(setup[1], {**review, key: value})
                with self.assertRaises(owner.RepairControlError):
                    self.capture(setup)
                self.assertEqual(owner._load_control(f.run_dir, "FEAT-001"), before)
                self.assertEqual(list((f.run_dir / "repairs/FEAT-001/events").glob("*.json")), events)
        write(setup[1], review)
        setup[2]["blocker_key"] = "caller|alias|cannot|renew"
        with self.assertRaisesRegex(owner.RepairControlError, "aliases"):
            self.capture(setup)

    def test_live_candidate_drift_denies_classification_and_dispatch_but_history_is_readable(self):
        setup = self.fixture()
        f, assignment, *_ = setup[0]
        event = self.capture(setup)["event"]
        diagnosis = owner.record_diagnosis(f.run_dir, validation_diagnosis(event))["diagnosis"]
        worker_file = Path(assignment["worktree"]) / assignment["write_claims"][0]["path"]
        before = worker_file.read_bytes()
        worker_file.write_bytes(before + b"\n# drift\n")
        self.assertEqual(owner._load_event(f.run_dir, "FEAT-001", event["event_id"]), event)
        with self.assertRaises(owner.RepairControlError):
            owner.classify_failure(f.run_dir, "FEAT-001", event["event_id"], diagnosis["diagnosis_id"])
        worker_file.write_bytes(before)
        classification = owner.classify_failure(f.run_dir, "FEAT-001", event["event_id"], diagnosis["diagnosis_id"])["classification"]
        worker_file.write_bytes(before + b"\n# drift\n")
        with self.assertRaises(owner.RepairControlError):
            owner.begin_remediation(f.run_dir, "FEAT-001", classification["classification_id"], "localized",
                                    "Fresh format remedy.", "evidence/fresh.json")
        self.assertEqual(owner._issue_count(f.run_dir, "FEAT-001", event["blocker_key"]), 1)
        worker_file.write_bytes(before)

    def test_event_control_publication_interruptions_replay_once(self):
        setup = self.fixture()
        f = setup[0][0]
        original_write = owner._write_json_atomic
        tripped = False
        def interrupted(path, value):
            nonlocal tripped
            if path == owner._control_path(f.run_dir, "FEAT-001") and not tripped:
                tripped = True
                raise OSError("synthetic interruption before control")
            return original_write(path, value)
        with mock.patch.object(owner, "_write_json_atomic", side_effect=interrupted):
            with self.assertRaises(owner.RepairControlError):
                self.capture(setup)
        self.assertEqual(owner._load_control(f.run_dir, "FEAT-001"), setup[3])
        store = owner._store_immutable
        def unpublished(path, value, label):
            if label == "recurrence publication":
                raise OSError("synthetic interruption after control")
            return store(path, value, label)
        with mock.patch.object(owner, "_store_immutable", side_effect=unpublished):
            with self.assertRaises(owner.RepairControlError):
                self.capture(setup)
        result = self.capture(setup)
        self.assertFalse(result["created"])
        self.assertEqual(len(result["control"]["suspended_repairs"]), 2)
        self.assertEqual(result["control"]["feature_dispatches"], 2)
        self.assertEqual(self.capture(setup), result)

    def test_generic_event_alias_and_mutated_proof_are_denied(self):
        setup = self.fixture()
        f = setup[0][0]
        event = self.capture(setup)["event"]
        with self.assertRaisesRegex(owner.RepairControlError, "typed capture"):
            owner.record_failure_event(f.run_dir, event)
        path = f.run_dir / "repairs/FEAT-001/recurrences" / (event["recurrence"]["sha256"] + ".json")
        proof = read(path)
        changed = copy.deepcopy(proof)
        changed["blocker_key"] = "another|alias|cannot|renew"
        write(path, changed)
        with self.assertRaises(owner.RepairControlError):
            owner._load_event(f.run_dir, "FEAT-001", event["event_id"])
        write(path, proof)
        cause = f.run_dir / "evidence/recurrence-cause.json"
        write(cause, {"changed": True})
        with self.assertRaises(owner.RepairControlError):
            owner._load_event(f.run_dir, "FEAT-001", event["event_id"])

    def test_unknown_diagnostic_input_is_rejected_before_proof_persistence(self):
        setup = self.fixture()
        f = setup[0][0]
        setup[2]["ignored_input"] = {"unreviewed": "harmless-private-sentinel"}
        with self.assertRaises(owner.RepairControlError):
            self.capture(setup)
        self.assertFalse(list((f.run_dir / "repairs/FEAT-001/recurrences").glob("*.json")))
        self.assertEqual(owner._load_control(f.run_dir, "FEAT-001"), setup[3])

    def test_raw_whitespace_is_bounded_before_proof_persistence(self):
        setup = self.fixture()
        f = setup[0][0]
        setup[2]["observed"] = " " * (4 * 1024 * 1024) + setup[2]["observed"]
        with self.assertRaises(owner.RepairControlError):
            self.capture(setup)
        self.assertFalse(list((f.run_dir / "repairs/FEAT-001/recurrences").glob("*.json")))
        self.assertEqual(owner._load_control(f.run_dir, "FEAT-001"), setup[3])

    def test_control_before_journal_interruption_reconciles_exact_event_once(self):
        setup = self.fixture()
        f = setup[0][0]
        original = owner._append_journal
        def interrupted(run, execution, action, transition, **values):
            if action == "failure-recorded":
                raise OSError("synthetic interruption before journal")
            return original(run, execution, action, transition, **values)
        with mock.patch.object(owner, "_append_journal", side_effect=interrupted):
            with self.assertRaises(owner.RepairControlError):
                self.capture(setup)
        result = self.capture(setup)
        self.capture(setup)
        import json
        rows = [json.loads(line) for line in owner._journal_path(f.run_dir, "FEAT-001").read_text().splitlines()]
        self.assertEqual(sum(row["event"] == "failure-recorded" and row.get("event_id") == result["event"]["event_id"]
                             for row in rows), 1)

    def test_complete_proof_bound_matches_indented_ascii_writer(self):
        from types import SimpleNamespace
        api = SimpleNamespace(RepairControlError=owner.RepairControlError, _reject_sensitive=owner._reject_sensitive)
        # ASCII escaping expands this small Unicode input beyond the 4 MiB
        # on-disk bound. Checking compact or UTF-8 content alone would miss it.
        value = {"history": "\u00e9" * 700000}
        import json
        self.assertLess(len(json.dumps(value, ensure_ascii=False).encode()), 4 * 1024 * 1024)
        with self.assertRaisesRegex(owner.RepairControlError, "record bound"):
            recurrence.validate_proof(api, value)
        recurrence.validate_proof(api, {"history": "bounded reviewed history"})


if __name__ == "__main__":
    unittest.main()
