"""Real-Git dispatch observations; native identities and memory are synthetic."""
from datetime import datetime, timezone
import fcntl
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import workflow_capacity as capacity
import workflow_dispatch_status as dispatch
import workflow_execution as engine
from workflow_state import WorkflowError, digest, read, write


class DispatchStatusTests(unittest.TestCase):
    def test_prerequisite_observer_tracks_absence_and_rejects_malformed_pointer_without_git(self):
        with tempfile.TemporaryDirectory() as home:
            run = Path(home).resolve()
            pointer = run / "repairs/FEAT-001/prerequisite-work/current.json"
            prepared = pointer.parent / "prepare.json"
            snapshot = dispatch.Snapshot()
            with mock.patch.object(subprocess, "run", side_effect=AssertionError("observer must not execute Git")):
                self.assertIsNone(dispatch._prerequisite_observation(snapshot, run, "FEAT-001"))
                self.assertIn(pointer, snapshot.records)
                self.assertIn(prepared, snapshot.records)
                snapshot.verify()
                write(pointer, {"schema": "foreign", "receipt_sha256": "a" * 64})
                with self.assertRaises(WorkflowError) as changed:
                    snapshot.verify()
                self.assertEqual(changed.exception.code, "DISPATCH_STATUS_CHANGED")
                with self.assertRaises(WorkflowError) as malformed:
                    dispatch._prerequisite_observation(dispatch.Snapshot(), run, "FEAT-001")
                self.assertEqual(malformed.exception.code, "DISPATCH_STATUS_INVALID")
                pointer.unlink()
                write(prepared, {"schema": "incomplete"})
                partial = dispatch.Snapshot()
                with self.assertRaises(WorkflowError) as interrupted:
                    dispatch._prerequisite_observation(partial, run, "FEAT-001")
                self.assertEqual(interrupted.exception.code, "DISPATCH_STATUS_INVALID")
                self.assertIn(prepared, partial.records)
                self.assertIn(pointer, partial.records)

    def fixture(self, tasks=3, *, prepare=True, seal_tdd=True):
        from test_workflow_contracts import DirectExecutionTests
        from test_workflow_fixture import prepare_execution, seed_validation, seed_readiness
        from workflow_factory import activate
        from workflow_validation import plan_path
        f = DirectExecutionTests()
        f.workflow_owner = "agentic-sdlc"
        f.worker_limit = 8
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.addCleanup(f.tearDown)
        memory = mock.patch.object(capacity, "_memory_sample", side_effect=lambda: {
            "status": "normal", "method": "darwin_reclaimable_estimate",
            "observed_at": datetime.now(timezone.utc).isoformat(), "available_bytes": 16 * capacity.GIB})
        memory.start()
        self.addCleanup(memory.stop)
        cpu = mock.patch.object(capacity, "_cpu_sample", side_effect=lambda *_: {
            "status": "normal", "method": "host_load_average_1m", "logical_cpus": 8,
            "load_average_1m": 1.0, "load_limit": 6.4, "host_method": "linux_memavailable",
            "host_observed_at": datetime.now(timezone.utc).isoformat(),
            "observed_at": datetime.now(timezone.utc).isoformat()})
        cpu.start()
        self.addCleanup(cpu.stop)
        f.plan.write_text("# FEAT-001 Plan v1\n\n## Task Graph\n" + "".join(
            f"\n### TASK-{i:03d}\n\n- Requirements: none\n- Goal: write job{i}.txt\n"
            f"- Depends on: none\n- Write claims: exact: job{i}.txt\n- Conflict domains: runtime:job{i}\n"
            "- Validation: verify task identifier\n- Done criteria: expected identifier is present\n"
            "- Rollback or stop conditions: stop on changed scope\n" for i in range(1, tasks + 1)))
        plan_path(f.plan).unlink()  # Unadmitted fixture draft, never production history.
        seed_validation(f.plan)
        self.refresh_native(f)
        run = read(f.run_dir / "run.json")
        write(f.run_dir / "current-state.json", {"state_version": 2, "run_id": f.run_dir.name,
              "project_id": run["project_id"], "current_execution": None, "checkpoint_id": "checkpoint-0001",
              "current_phase": "sdlc-auto-steering", "status": "running", "needs_human": False})
        activate(f.run_dir, expected_policy=capacity.digest(capacity.policy(f.run_dir)), session=f.session)
        if prepare:
            prepare_execution(f.run_dir, f.project, "FEAT-001", f.plan, 8, session=f.session)
            if seal_tdd:
                engine.seal_tdd_base(f.run_dir, "FEAT-001", "test: dispatch fixture base")
        else:
            seed_readiness(f.run_dir, "FEAT-001", f.plan, session=f.session)
        return f

    def refresh_native(self, f, slots=8):
        from test_workflow_execution import capacity_fixture
        write(f.run_dir / "host-capacity.json", capacity_fixture(f.run_dir, slots))

    def observe(self, f):
        result = dispatch.dispatch_status(f.run_dir, session=f.session)
        if result["status"] != "observed":
            dispatch._snapshot(f.run_dir, f.session)  # Expose the fixture failure, no effects.
        self.assertEqual(result["status"], "observed", result)
        return result

    def inventory(self, root):
        return {p.relative_to(root).as_posix(): (p.stat().st_mode, hashlib.sha256(p.read_bytes()).hexdigest())
                for p in root.rglob("*") if p.is_file() and not p.is_symlink()}

    def test_prepared_unsealed_reports_initial_tdd_not_dispatch(self):
        f = self.fixture(seal_tdd=False)
        with self.assertRaisesRegex(engine.ExecutionError, "wave preparation is not allowed"):
            engine.prepare_wave(f.run_dir, "FEAT-001", "WAVE-001")
        self.set_phase(f, current_phase="sdlc-tdd")
        before = self.inventory(f.home)
        observed = self.observe(f)
        row = observed["executions"][0]
        self.assertEqual((row["coordinator_status"], row["phase"]), ("prepared", "sdlc-tdd"))
        self.assertEqual((row["ready_count"], row["reserved_count"]), (3, 0))
        self.assertEqual([task["status"] for task in row["tasks"]], ["planned"] * 3)
        self.assertIn("initial_tdd_required", row["blockers"])
        self.assertEqual([hint["action"] for hint in observed["suggested_actions"]], ["continue-initial-tdd"])
        self.assertEqual(observed["cycle"]["next_action"], "continue-initial-tdd")
        self.assertIn("initial_tdd_required", observed["cycle"]["underfill_reasons"])
        self.assertEqual(observed["capacity"]["available_before_owner_recheck"], 8)
        self.assertEqual(self.inventory(f.home), before)
        for task in row["tasks"]:
            self.assertFalse(engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", task["task_id"]).exists())

    def test_tdd_sealed_reports_prepare_wave(self):
        f = self.fixture(seal_tdd=False)
        engine.seal_tdd_base(f.run_dir, "FEAT-001", "test: initial TDD completed")
        observed = self.observe(f)
        row = observed["executions"][0]
        self.assertEqual(row["coordinator_status"], "tdd_sealed")
        self.assertEqual(row["ready_count"], 3)
        self.assertNotIn("initial_tdd_required", row["blockers"])
        self.assertEqual([hint["action"] for hint in row["suggested_actions"]], ["prepare-wave"])
        self.assertEqual(observed["cycle"]["next_action"], "dispatch-ready-work")

    def test_actionless_repair_keeps_bounded_owner_review_without_launch_authority(self):
        f = self.fixture(2)
        self.set_phase(f, current_phase="sdlc-implement-plan", next_recommended_skill="sdlc-implement-plan")
        coordinator_path = engine.coordinator_path(f.run_dir, "FEAT-001")
        coordinator = read(coordinator_path)
        # Model the current projection shape, not admission of a TEST revision.
        write(coordinator_path, {**coordinator, "status": "waves_running"})
        control = f.run_dir / "repairs/FEAT-001/repair-control.json"
        repair = {"status": "remediating", "current_event_id": "a" * 64}
        write(control, repair)
        before = self.inventory(f.home)
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("observer must not execute Git")), \
                mock.patch.object(Path, "glob", side_effect=AssertionError("observer must not scan history")), \
                mock.patch.object(Path, "rglob", side_effect=AssertionError("observer must not scan history")):
            observed = self.observe(f)
        row = observed["executions"][0]
        self.assertEqual(row["blockers"], ["repair_route_requires_review"])
        self.assertEqual((row["ready_count"], row["reserved_count"], row["workflow_running_count"]), (2, 0, 0))
        self.assertFalse(row["readiness_verified"])
        self.assertEqual(row["suggested_actions"], [{
            **dispatch._hint("FEAT-001", "review-next-phase-and-conflicts"),
            "wave_id": "WAVE-001", "repair_sha256": digest(repair)}])
        self.assertEqual(observed["suggested_actions"], row["suggested_actions"])
        self.assertEqual(observed["cycle"]["next_action"], "advance-planning")
        self.assertFalse(observed["cycle"]["completion_authority"])
        self.assertEqual(self.inventory(f.home), before)
        for action, expected in (("prepare-wave", "dispatch-ready-work"),
                                 ("verify-termination-and-admit", "reconcile-native-results"),
                                 ("continue-repair", "continue-repair"),
                                 ("continue-delivery-gates", "advance-delivery")):
            hints = [*observed["suggested_actions"], dispatch._hint("FEAT-002", action)]
            self.assertEqual(dispatch._cycle({**observed, "suggested_actions": hints})["next_action"], expected)
        with mock.patch.object(capacity, "_memory_sample", return_value={"status": "unknown"}):
            pressured = self.observe(f)
        self.assertEqual(pressured["suggested_actions"], row["suggested_actions"])
        self.assertEqual(pressured["capacity"]["available_before_owner_recheck"], 0)
        self.assertIn("memory_admission_unavailable", pressured["blockers"])
        self.set_phase(f, status="paused")
        paused = self.observe(f)
        self.assertIn("phase_paused", paused["executions"][0]["blockers"])
        self.assertEqual(paused["suggested_actions"], row["suggested_actions"])
        self.assertEqual(read(control), repair)

    def test_prerequisite_projection_scopes_launch_hints_without_waiving_other_fences(self):
        f = self.fixture()
        self.set_phase(f, current_phase="sdlc-implement-plan", next_recommended_skill="sdlc-implement-plan")
        control = f.run_dir / "repairs/FEAT-001/repair-control.json"
        write(control, {"status": "revalidation_required"})
        projection = {"status": "active", "receipt_sha256": "a" * 64, "cursor_id": "b" * 64,
                      "next_recommended_skill": "sdlc-implement-plan", "completion_ready": False,
                      "phase_skills": ["sdlc-auto-steering", "sdlc-implement-plan"],
                      "task_ids": ["TASK-001", "TASK-002", "TASK-003"],
                      "waves": {"WAVE-001": ["TASK-001", "TASK-002", "TASK-003"]}}
        before = self.inventory(f.home)
        # The owner projection is synthetic here; the real-Git prerequisite owner
        # fixture separately proves receipt eligibility and effectful admission.
        with mock.patch.object(dispatch, "_prerequisite_observation", return_value=projection), \
                mock.patch.object(subprocess, "run", side_effect=AssertionError("observer must not execute Git")):
            observed = self.observe(f)
        row = observed["executions"][0]
        self.assertNotIn("repair_route_requires_review", row["blockers"])
        self.assertFalse(row["prerequisite_work"]["readiness_verified"])
        self.assertEqual([hint["action"] for hint in row["suggested_actions"]], ["prepare-wave"])
        self.assertEqual(observed["cycle"]["next_action"], "dispatch-ready-work")
        self.assertEqual(before, self.inventory(f.home))
        for changed in (None, {**projection, "status": "completed", "phase_skills": []},
                        {**projection, "waves": {"WAVE-001": ["TASK-001"]}},
                        {**projection, "task_ids": ["TASK-001"]},
                        {**projection, "next_recommended_skill": "sdlc-auto-steering"}):
            with self.subTest(projection=changed), \
                    mock.patch.object(dispatch, "_prerequisite_observation", return_value=changed):
                denied = self.observe(f)
            self.assertIn("repair_route_requires_review", denied["executions"][0]["blockers"])
            self.assertFalse(any(hint["action"] in {"prepare-wave", "refill-wave", "arm-task"}
                                 for hint in denied["suggested_actions"]))
        with mock.patch.object(dispatch, "_prerequisite_observation", return_value=projection):
            self.set_phase(f, status="paused")
            denied = self.observe(f)
            self.assertIn("phase_paused", denied["executions"][0]["blockers"])
            self.assertFalse(any(hint["action"] == "prepare-wave" for hint in denied["suggested_actions"]))
            self.set_phase(f, status="running", next_recommended_skill="sdlc-auto-steering")
            pending = self.observe(f)
            self.assertEqual([hint["action"] for hint in pending["suggested_actions"]],
                             ["continue-prerequisite-work"])
            self.assertIn("repair_route_requires_review", pending["executions"][0]["blockers"])
        self.assertEqual(read(control), {"status": "revalidation_required"})

    def test_prerequisite_completion_hint_uses_repair_owner_and_preserves_peer_priority(self):
        f = self.fixture()
        self.set_phase(f, current_phase="sdlc-implement-plan", next_recommended_skill="sdlc-implement-plan")
        write(f.run_dir / "repairs/FEAT-001/repair-control.json", {"status": "revalidation_required"})
        projection = {"status": "active", "receipt_sha256": "a" * 64, "cursor_id": "b" * 64,
                      "next_recommended_skill": "sdlc-classify-failure", "completion_ready": True,
                      "phase_skills": ["sdlc-classify-failure"],
                      "task_ids": ["TASK-001", "TASK-002", "TASK-003"],
                      "waves": {"WAVE-001": ["TASK-001", "TASK-002", "TASK-003"]}}
        with mock.patch.object(dispatch, "_prerequisite_observation", return_value=projection):
            observed = self.observe(f)
        self.assertEqual([hint["action"] for hint in observed["suggested_actions"]],
                         ["complete-prerequisite-work"])
        self.assertEqual(observed["suggested_actions"][0]["owner"], "sdlc-classify-failure")
        self.assertEqual(observed["cycle"]["next_action"], "complete-prerequisite-work")
        for action, expected in (("prepare-wave", "dispatch-ready-work"),
                                 ("verify-termination-and-admit", "reconcile-native-results")):
            hints = [*observed["suggested_actions"], dispatch._hint("FEAT-002", action)]
            self.assertEqual(dispatch._cycle({**observed, "suggested_actions": hints})["next_action"], expected)

    def test_initial_tdd_cycle_preserves_eligible_peer_precedence(self):
        f = self.fixture(seal_tdd=False)
        observed = self.observe(f)
        initial = dispatch._hint("SLICE-001", "continue-initial-tdd")
        cases = (
            ("verify-termination-and-admit", "reconcile-native-results"),
            ("observe-native-claim", "reconcile-native-results"),
            ("prepare-wave", "dispatch-ready-work"),
            ("resume-prepare", "dispatch-ready-work"),
            ("refill-wave", "dispatch-ready-work"),
            ("arm-task", "dispatch-ready-work"),
            ("integrate-wave", "advance-delivery"),
            ("continue-delivery-gates", "advance-delivery"),
            ("review-next-phase-and-conflicts", "continue-initial-tdd"),
            ("review-and-register-program-slice", "continue-initial-tdd"),
        )
        for peer_action, expected in cases:
            with self.subTest(peer_action=peer_action):
                peer = dispatch._hint("SLICE-002", peer_action)
                for hints in ([initial, peer], [peer, initial]):
                    value = dict(observed, suggested_actions=hints)
                    self.assertEqual(dispatch._cycle(value)["next_action"], expected)

    def test_blocked_receipts_route_owner_without_releasing_claims(self):
        for status in ("blocked", "replan_required"):
            with self.subTest(status=status):
                f = self.fixture(3)
                assignments = engine.prepare_wave(f.run_dir, "FEAT-001", "WAVE-001")
                first = assignments[-1]
                f.result_start(first)
                receipt, _, received = f.result_ingest(first, status)
                before = self.inventory(f.home)
                observed = self.observe(f)
                row = observed["executions"][0]
                task = row["tasks"][-1]
                self.assertEqual((row["workflow_running_count"], row["reserved_count"]), (1, 3))
                self.assertEqual(observed["capacity"]["run_reserved"], 3)
                self.assertEqual(observed["capacity"]["available_before_owner_recheck"], 5)
                self.assertEqual(task["status"], "running")
                self.assertEqual(task["native_status"], "unobserved")
                self.assertIsNone(observed["native_running_count"])
                self.assertEqual(task["worker_result"], {
                    "status": status, "receipt_sha256": received["receipt_sha256"]})
                self.assertEqual(task["termination_evidence"], {
                    "status": "terminated", "sha256": read(receipt)["termination_sha256"],
                    "source": "canonical-worker-result-receipt", "live_observation": False})
                self.assertIn("worker_result_requires_classification", row["blockers"])
                self.assertNotIn("awaiting_worker_progress_or_intake", row["blockers"])
                self.assertEqual([hint["action"] for hint in observed["suggested_actions"]],
                                 ["classify-worker-failure"])
                self.assertEqual(observed["suggested_actions"][0]["owner"], "sdlc-classify-failure")
                self.assertEqual(observed["suggested_actions"][0]["task_id"], first["task_id"])
                self.assertEqual(observed["cycle"]["next_action"], "classify-worker-failure")
                self.assertEqual(self.inventory(f.home), before)

    def test_current_classified_receipt_continues_its_repair(self):
        f = self.fixture(1)
        assignment = engine.prepare_wave(f.run_dir, "FEAT-001", "WAVE-001")[0]
        f.result_start(assignment)
        receipt, _, _ = f.result_ingest(assignment, "blocked")
        f.result_classify_blocked(receipt)
        control = read(f.run_dir / "repairs/FEAT-001/repair-control.json")
        before = self.inventory(f.home)
        observed = self.observe(f)
        self.assertEqual(observed["cycle"]["next_action"], "continue-repair")
        self.assertEqual([hint["action"] for hint in observed["suggested_actions"]], ["continue-repair"])
        hint = observed["suggested_actions"][0]
        self.assertEqual(hint["execution_id"], "FEAT-001")
        self.assertEqual(hint["owner"], "sdlc-classify-failure")
        self.assertEqual(hint["repair_event_id"], control["current_event_id"])
        self.assertEqual(hint["worker_result_receipt_sha256"], read(receipt)["receipt_sha256"])
        self.assertEqual(self.inventory(f.home), before)
        event_path = f.run_dir / "repairs/FEAT-001/events" / (control["current_event_id"] + ".json")
        event = read(event_path)
        event["evidence_digests"]["worker_result"] = "sha256:" + "0" * 64
        write(event_path, event)
        self.assertEqual(dispatch.dispatch_status(f.run_dir, session=f.session)["status"], "unavailable")

    def test_receipt_observation_rejects_tampering_and_ignores_prior_attempt(self):
        f = self.fixture(1)
        assignment = engine.prepare_wave(f.run_dir, "FEAT-001", "WAVE-001")[0]
        f.result_start(assignment)
        receipt_path, termination_path, _ = f.result_ingest(assignment, "blocked")
        original = read(receipt_path)
        termination = read(termination_path)
        for change in ("digest", "attempt", "result", "termination", "foreign_path"):
            with self.subTest(change=change):
                receipt = dict(original)
                if change == "digest":
                    receipt["receipt_sha256"] = "0" * 64
                elif change == "attempt":
                    receipt["attempt"] += 1
                elif change == "result":
                    receipt["worker_result"] = {"status": "blocked"}
                elif change == "termination":
                    write(termination_path, dict(termination, status="running"))
                else:
                    receipt["termination_path"] = str(f.run_dir / "foreign-termination.json")
                if change != "digest":
                    receipt["receipt_sha256"] = digest({key: value for key, value in receipt.items()
                                                        if key != "receipt_sha256"})
                write(receipt_path, receipt)
                self.assertEqual(dispatch.dispatch_status(f.run_dir, session=f.session)["status"], "unavailable")
                write(receipt_path, original)
                write(termination_path, termination)
        state_path = engine.task_path(f.run_dir, "FEAT-001", "WAVE-001", assignment["task_id"])
        write(state_path, dict(read(state_path), attempt=2))
        # A prior receipt is not the current attempt, even if its bytes are invalid.
        write(receipt_path, {"invalid": "historical receipt must not be read"})
        before = self.inventory(f.home)
        observed = self.observe(f)
        self.assertNotIn("worker_result", observed["executions"][0]["tasks"][0])
        self.assertNotIn("classify-worker-failure", [hint["action"] for hint in observed["suggested_actions"]])
        self.assertEqual(self.inventory(f.home), before)

    def test_explicit_peer_coverage_routes_owner_and_invalid_coverage_fails_closed(self):
        from workflow_support_revision import _repair_owner
        owner = _repair_owner()
        f = self.fixture(1)
        assignment = engine.prepare_wave(f.run_dir, "FEAT-001", "WAVE-001")[0]
        f.result_start(assignment)
        _, _, receipt = f.result_ingest(assignment, "blocked")
        integration = read(engine.coordinator_path(f.run_dir, "FEAT-001"))["integration_head"]
        coverage_id, coverage_sha = "a" * 64, digest({})
        root = f.run_dir / "repairs/helper-peers/coverages"
        write(root / (coverage_id + ".json"), {})
        marker = root / (coverage_id + ".published.json")
        write(marker, {"coverage_sha256": coverage_sha})
        write(f.run_dir / "repairs/FEAT-001/helper-peer-coverage" / (receipt["receipt_sha256"] + ".json"), {
            "schema": "agentic-sdlc/helper-peer-coverage-index-v1", "coverage_id": coverage_id,
            "coverage_sha256": coverage_sha, "execution_id": "FEAT-001",
            "worker_result_receipt_sha256": receipt["receipt_sha256"]})
        # Exercise projection of the canonical owner's typed response, not proof admission.
        peer = {"kind": "helper-peer-coverage", "coverage_id": coverage_id, "coverage_sha256": coverage_sha,
                "peer_event_id": "b" * 64, "integration_commit": integration,
                "worker_result_receipt_sha256": receipt["receipt_sha256"],
                "source_dispatches": [{"execution_id": "FEAT-002", "dispatch_id": "c" * 64,
                                       "qualification_id": "d" * 64, "completion_sha256": "e" * 64}]}
        before = self.inventory(f.home)
        with mock.patch.object(owner, "_helper_peer_call", return_value=peer) as authority:
            observed = self.observe(f)
        authority.assert_called_once_with("authority", f.run_dir, "FEAT-001", receipt["receipt_sha256"], integration)
        self.assertEqual(observed["cycle"]["next_action"], "continue-repair")
        self.assertEqual(observed["capacity"]["run_reserved"], 1)
        hint = observed["suggested_actions"][0]
        self.assertEqual((hint["execution_id"], hint["task_id"]), ("FEAT-001", "TASK-001"))
        self.assertEqual(hint["repair_provenance"], {
            "kind": "helper-peer-coverage", "coverage_id": coverage_id, "coverage_sha256": coverage_sha,
            "peer_event_id": peer["peer_event_id"],
            "source_dispatches": [{"execution_id": "FEAT-002", "dispatch_id": "c" * 64}]})
        self.assertNotIn("dispatch_id", hint)
        self.assertEqual(self.inventory(f.home), before)
        for response in (None, dict(peer, worker_result_receipt_sha256="f" * 64)):
            with self.subTest(response=response), mock.patch.object(owner, "_helper_peer_call", return_value=response):
                self.assertEqual(dispatch.dispatch_status(f.run_dir, session=f.session)["status"], "unavailable")
        with mock.patch.object(owner, "_helper_peer_call", side_effect=owner.RepairControlError("REPAIR_NOT_AUTHORIZED", "stale proof")):
            self.assertEqual(dispatch.dispatch_status(f.run_dir, session=f.session)["status"], "unavailable")
        write(marker, {"coverage_sha256": "0" * 64})
        with mock.patch.object(owner, "_helper_peer_call", return_value=peer):
            self.assertEqual(dispatch.dispatch_status(f.run_dir, session=f.session)["status"], "unavailable")

    def test_incomplete_revision_publication_is_unavailable_without_effects(self):
        f = self.fixture(1)
        assignment = engine.prepare_wave(f.run_dir, "FEAT-001", "WAVE-001")[0]
        f.result_start(assignment)
        f.result_ingest(assignment, "blocked")
        # Partial or malformed publication is unknown, not healthy blocked work.
        for directory, record, code in (("helper-cohorts", "intent.json", "HELPER_COHORT_INVALID"),
                                        ("baseline-revisions", "prepare.json", "BASELINE_REVISION_INVALID")):
            with self.subTest(owner=directory):
                path = f.run_dir / directory / ("a" * 64) / record
                write(path, {})
                before = self.inventory(f.home)
                with mock.patch.object(engine, "assignment_path", side_effect=AssertionError("premature selection")):
                    observed = dispatch.dispatch_status(f.run_dir, session=f.session)
                self.assertEqual(observed["status"], "unavailable")
                self.assertEqual(observed["code"], code)
                self.assertEqual(observed["authority"], "none")
                self.assertEqual(observed["suggested_actions"], [])
                self.assertEqual(self.inventory(f.home), before)
                path.unlink()

    def test_failure_cycle_preserves_intake_and_independent_dispatch_priority(self):
        observed = {
            "policy_worker_limit": 8, "blockers": [], "executions": [],
            "program_discovery": {"candidates": []},
            "capacity": {"run_reserved": 4, "shared_reserved": 4, "native_observation": {"native_slots": 8},
                         "native_observation_age_seconds": 0, "native_effective_ceiling": 8,
                         "available_before_owner_recheck": 4},
        }
        for action in ("classify-worker-failure", "continue-repair"):
            failure = dispatch._hint("SLICE-001", action, task="TASK-001")
            for peer, expected in (("verify-termination-and-admit", "reconcile-native-results"),
                                   ("arm-task", "dispatch-ready-work"),
                                   ("refill-wave", "dispatch-ready-work"),
                                   ("continue-delivery-gates", action),
                                   ("continue-initial-tdd", action),
                                   ("review-next-phase-and-conflicts", action)):
                with self.subTest(action=action, peer=peer):
                    hint = dispatch._hint("SLICE-002", peer)
                    for hints in ([failure, hint], [hint, failure]):
                        self.assertEqual(dispatch._cycle(dict(observed, suggested_actions=hints))["next_action"], expected)

    def test_eight_slots_refill_two_after_admission_while_six_continue(self):
        f = self.fixture(10)
        assignments = engine.prepare_wave(f.run_dir, "FEAT-001", "WAVE-001")
        self.assertEqual(len(assignments), 8)
        for item in assignments:
            f.result_start(item)
        before = self.observe(f)
        self.assertEqual((before["workflow_running_count"], before["capacity"]["run_reserved"]), (8, 8))
        self.assertEqual(before["executions"][0]["ready_count"], 2)
        self.assertIsNone(before["native_running_count"])
        for task in ("TASK-009", "TASK-010"):
            self.assertFalse(engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", task).exists())
        peers = {item["task_id"]: engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", item["task_id"]).read_bytes()
                 for item in assignments[2:]}
        for item in assignments[:2]:
            f.finish(item, admit=False)
        waiting = self.observe(f)
        self.assertEqual(waiting["cycle"]["next_action"], "reconcile-native-results")
        self.assertEqual(waiting["awaiting_admission_count"], 2)
        self.assertEqual(waiting["capacity"]["available_before_owner_recheck"], 0)
        self.assertEqual(engine.refill_wave(f.run_dir, "FEAT-001", "WAVE-001"), [])
        for item in assignments[:2]:
            engine.admit_task(f.run_dir, "FEAT-001", "WAVE-001", item["task_id"], f.observation(item))
        self.refresh_native(f)
        free = self.observe(f)
        self.assertEqual(free["capacity"]["available_before_owner_recheck"], 2)
        self.assertEqual(free["cycle"]["next_action"], "dispatch-ready-work")
        self.assertEqual(free["cycle"]["unfilled_policy_slots"], 2)
        replacement = engine.refill_wave(f.run_dir, "FEAT-001", "WAVE-001")
        self.assertEqual([item["task_id"] for item in replacement], ["TASK-009", "TASK-010"])
        for item in replacement:
            f.result_start(item)
        self.assertEqual(self.observe(f)["workflow_running_count"], 8)
        self.assertEqual(engine.refill_wave(f.run_dir, "FEAT-001", "WAVE-001"), [])
        for task, contents in peers.items():
            self.assertEqual(engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", task).read_bytes(), contents)
            self.assertEqual(read(engine.task_path(f.run_dir, "FEAT-001", "WAVE-001", task))["status"], "running")

    def test_read_only_cli_and_foreign_identity(self):
        f = self.fixture()
        before = self.inventory(f.home)
        value = self.observe(f)
        self.assertEqual(self.inventory(f.home), before)
        self.assertEqual(value["policy_worker_limit"], 8)
        self.assertTrue(all(item["eligibility"] == "requires_owner_recheck" for item in value["suggested_actions"]))
        with self.assertRaises(WorkflowError) as error:
            dispatch.dispatch_status(f.run_dir, session="foreign-native")
        self.assertEqual(error.exception.code, "OWNERSHIP_INVALID")
        cli = subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("workflow_transition.py")),
                              "dispatch-status", "--run-dir", str(f.run_dir)], capture_output=True, text=True)
        self.assertEqual(cli.returncode, 0, cli.stderr + cli.stdout)
        self.assertEqual(json.loads(cli.stdout)["result"]["status"], "observed")
        self.assertEqual(self.inventory(f.home), before)

    def test_busy_missing_lock_and_absent_registry_never_free_slots(self):
        f = self.fixture()
        path = f.run_dir.parent / "transition.lock"
        with path.open("rb") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            busy = dispatch.dispatch_status(f.run_dir, session=f.session)
            self.assertEqual(busy["status"], "busy")
            self.assertIsNone(busy["available_before_owner_recheck"])
        old = path.read_bytes()
        path.unlink()
        self.assertEqual(dispatch.dispatch_status(f.run_dir, session=f.session)["status"], "unavailable")
        self.assertFalse(path.exists())
        path.write_bytes(old)
        path.chmod(0o600)
        registry = f.home / "workflow-capacity/reservations.json"
        registry.unlink()
        self.assertEqual(dispatch.dispatch_status(f.run_dir, session=f.session)["status"], "unavailable")
        self.assertFalse(registry.exists())

    def test_memory_native_and_shared_reservations_are_distinct(self):
        f = self.fixture()
        self.refresh_native(f, 0)
        self.assertEqual(self.observe(f)["capacity"]["available_before_owner_recheck"], 0)
        native_path = f.run_dir / "host-capacity.json"
        stale = read(native_path)
        stale["observed_at"] = "2000-01-01T00:00:00+00:00"
        write(native_path, stale)
        stale_observation = self.observe(f)["capacity"]
        self.assertEqual(stale_observation["native_effective_ceiling"], 1)
        self.assertGreater(stale_observation["native_observation_age_seconds"], 60)
        stale_cycle = self.observe(f)["cycle"]
        self.assertTrue(stale_cycle["refresh_native_capacity"])
        self.assertIn("native_capacity_refresh_required", stale_cycle["underfill_reasons"])
        self.refresh_native(f)
        with mock.patch.object(capacity, "_memory_sample", return_value={"status": "unknown"}):
            value = self.observe(f)
        self.assertEqual(value["capacity"]["available_before_owner_recheck"], 0)
        self.assertIn("memory_admission_unavailable", value["blockers"])
        registry = f.home / "workflow-capacity/reservations.json"
        state = read(registry)
        peer = dict(state["runs"][str(f.run_dir)])
        peer.update(workers=[f"FEAT-999/WAVE-001/TASK-{i:03d}" for i in range(1, 8)], native_ceiling=8)
        state["runs"][str(f.run_dir.parent / "synthetic-peer-run")] = peer
        write(registry, state)
        shared = self.observe(f)
        self.assertEqual(shared["capacity"]["shared_reserved"], 7)
        self.assertEqual(shared["capacity"]["available_before_owner_recheck"], 1)
        # A local reservation lacking a matching current task is retained/flagged.
        state["runs"][str(f.run_dir)]["workers"] = ["FEAT-001/WAVE-001/TASK-001"]
        write(registry, state)
        mismatch = self.observe(f)
        self.assertIn("reservation_inventory_requires_reconciliation", mismatch["blockers"])
        self.assertEqual(mismatch["capacity"]["available_before_owner_recheck"], 0)

    def test_fresh_native_capacity_replaces_own_retained_ceiling_before_refill(self):
        f = self.fixture(4)
        self.refresh_native(f, 1)
        original = engine.prepare_wave(f.run_dir, "FEAT-001", "WAVE-001")
        self.assertEqual([item["task_id"] for item in original], ["TASK-001"])
        f.result_start(original[0])
        registry = f.home / "workflow-capacity/reservations.json"
        self.assertEqual(read(registry)["runs"][str(f.run_dir)]["native_ceiling"], 1)
        self.refresh_native(f, 4)
        before = self.inventory(f.home)
        observed = self.observe(f)
        self.assertEqual(observed["capacity"]["native_effective_ceiling"], 4)
        self.assertEqual(observed["capacity"]["run_reserved"], 1)
        self.assertEqual(observed["capacity"]["shared_reserved"], 1)
        self.assertEqual(observed["capacity"]["available_before_owner_recheck"], 3)
        self.assertIn("refill-wave", [hint["action"] for hint in observed["suggested_actions"]])
        self.assertEqual(observed["authority"], "advisory")
        self.assertEqual(self.inventory(f.home), before)
        replacement = engine.refill_wave(f.run_dir, "FEAT-001", "WAVE-001")
        self.assertEqual([item["task_id"] for item in replacement], ["TASK-002", "TASK-003", "TASK-004"])
        self.assertEqual(read(registry)["runs"][str(f.run_dir)]["native_ceiling"], 4)

    def test_fresh_native_capacity_preserves_other_held_run_limits(self):
        f = self.fixture(4)
        self.refresh_native(f, 1)
        engine.prepare_wave(f.run_dir, "FEAT-001", "WAVE-001")
        self.refresh_native(f, 4)
        registry = f.home / "workflow-capacity/reservations.json"
        state = read(registry)
        peer_key = str(f.run_dir.parent / "synthetic-peer-run")
        peer = dict(state["runs"][str(f.run_dir)])
        state["runs"][peer_key] = peer
        for ceiling, workers, expected in ((1, ["FEAT-999/WAVE-001/TASK-001"], 0),
                                            (3, ["FEAT-999/WAVE-001/TASK-001"], 1),
                                            (9, ["FEAT-999/WAVE-001/TASK-001"], 2),
                                            (0, [], 3)):
            with self.subTest(ceiling=ceiling, workers=workers):
                peer.update(native_ceiling=ceiling, workers=workers)
                write(registry, state)
                before = self.inventory(f.home)
                observed = self.observe(f)
                self.assertEqual(observed["capacity"]["run_reserved"], 1)
                self.assertEqual(observed["capacity"]["shared_reserved"], 1 + len(workers))
                self.assertEqual(observed["capacity"]["available_before_owner_recheck"], expected)
                self.assertEqual(self.inventory(f.home), before)

    def test_own_ceiling_projection_preserves_fallback_and_resource_denials(self):
        f = self.fixture(4)
        self.refresh_native(f, 1)
        engine.prepare_wave(f.run_dir, "FEAT-001", "WAVE-001")
        self.refresh_native(f, 4)
        native_path = f.run_dir / "host-capacity.json"
        original = read(native_path)
        for observation in (None, dict(original, observed_at="2000-01-01T00:00:00+00:00"),
                            dict(original, observed_at="2999-01-01T00:00:00+00:00"),
                            dict(original, native_slots=None)):
            with self.subTest(observation=observation):
                if observation is None:
                    native_path.unlink()
                else:
                    write(native_path, observation)
                before = self.inventory(f.home)
                observed = self.observe(f)
                self.assertEqual(observed["capacity"]["native_effective_ceiling"], 1)
                self.assertEqual(observed["capacity"]["available_before_owner_recheck"], 0)
                self.assertEqual(self.inventory(f.home), before)
        for observation in (dict(original, native_slots=-1), dict(original, observed_at="invalid")):
            with self.subTest(malformed=observation):
                write(native_path, observation)
                before = self.inventory(f.home)
                observed = dispatch.dispatch_status(f.run_dir, session=f.session)
                self.assertEqual((observed["status"], observed["authority"]), ("unavailable", "none"))
                self.assertIsNone(observed["available_before_owner_recheck"])
                self.assertEqual(self.inventory(f.home), before)
        self.refresh_native(f, 4)
        for probe, sample, blocker in (
                ("_memory_sample", {"status": "unknown"}, "memory_admission_unavailable"),
                ("_memory_sample", {"status": "critical"}, "memory_admission_unavailable"),
                ("_cpu_sample", {"status": "busy"}, "cpu_admission_unavailable"),
                ("_cpu_sample", {"status": "unknown"}, "cpu_admission_unavailable")):
            with self.subTest(probe=probe, sample=sample), mock.patch.object(capacity, probe, return_value=sample):
                before = self.inventory(f.home)
                observed = self.observe(f)
                self.assertEqual(observed["capacity"]["available_before_owner_recheck"], 0)
                self.assertIn(blocker, observed["blockers"])
                self.assertEqual(self.inventory(f.home), before)

    def set_phase(self, f, **changes):
        from workflow_state import digest
        root = f.run_dir / "phase/FEAT-001"
        state = read(root / "current-state.json")
        state.update(changes)
        write(root / "current-state.json", state)
        pointer = read(root / "checkpoints/latest.json")
        checkpoint = read(f.run_dir / pointer["path"])
        checkpoint["state"] = state
        write(f.run_dir / pointer["path"], checkpoint)
        pointer["sha256"] = digest(checkpoint)
        write(root / "checkpoints/latest.json", pointer)

    def test_review_fences_partitions_and_current_only_reads(self):
        f = self.fixture()
        assignments = engine.prepare_wave(f.run_dir, "FEAT-001", "WAVE-001")
        self.set_phase(f, status="paused")
        with self.subTest("paused assigned task cannot arm"):
            value = self.observe(f)
            self.assertFalse(any(h["action"] in {"arm-task", "arm-or-observe-claim"} for h in value["suggested_actions"]))
        self.set_phase(f, status="running")
        wavepath = engine.wave_path(f.run_dir, "FEAT-001", "WAVE-001")
        saved = read(wavepath)
        wave = dict(saved, status="preparing")
        write(wavepath, wave)
        with self.subTest("memory fence blocks preparation resume"):
            with mock.patch.object(capacity, "_memory_sample", return_value={"status": "unknown"}):
                value = self.observe(f)
            self.assertFalse(any(h["action"] == "resume-prepare" for h in value["suggested_actions"]))
        write(wavepath, saved)
        f.result_start(assignments[0])
        registry = f.home / "workflow-capacity/reservations.json"
        capacity_saved = read(registry)
        for queued in (False, True):
            with self.subTest("running partition", queued=queued):
                wave = read(wavepath)
                wave["active_task_ids"].remove("TASK-001")
                if queued:
                    wave["ready_task_ids"].append("TASK-001")
                write(wavepath, wave)
                state = read(registry)
                state["runs"][str(f.run_dir)]["workers"].remove("FEAT-001/WAVE-001/TASK-001")
                write(registry, state)
                self.assertEqual(dispatch.dispatch_status(f.run_dir, session=f.session)["status"], "unavailable")
            write(wavepath, saved)
            write(registry, capacity_saved)
        with self.subTest("done run never suggests work"):
            runpath = f.run_dir / "run.json"
            saved_run = read(runpath)
            write(runpath, dict(saved_run, status="done"))
            value = self.observe(f)
            self.assertIn("run_fenced_or_inactive", value["blockers"])
            self.assertEqual(value["capacity"]["available_before_owner_recheck"], 0)
            self.assertFalse(any(h["action"] in {"arm-task", "resume-prepare", "refill-wave", "prepare-wave"}
                                 for h in value["suggested_actions"]))
            write(runpath, saved_run)
        with self.subTest("bounded read excludes historical validation"):
            with mock.patch("workflow_objectives.validate_run", side_effect=AssertionError("history read")), \
                 mock.patch.object(Path, "glob", side_effect=AssertionError("history glob")), \
                 mock.patch.object(Path, "rglob", side_effect=AssertionError("history rglob")):
                self.assertEqual(dispatch.dispatch_status(f.run_dir, session=f.session)["status"], "observed")

    def test_diagnostic_reservations_are_counted_without_blocking_other_work(self):
        f = self.fixture()
        from test_workflow_diagnostics import POLICY, repair_control
        import workflow_diagnostics
        from test_repair_control import failure_payload
        event = repair_control.record_failure_event(f.run_dir, failure_payload())["event"]
        evidence = f.run_dir / "evidence/FEAT-001/diagnostic.txt"
        evidence.parent.mkdir(parents=True, exist_ok=True)
        evidence.write_text("Synthetic bounded observation.\n")
        questions = [{"question": f"Inspect independent boundary {i}",
                      "evidence": ["evidence/FEAT-001/diagnostic.txt"]} for i in range(2)]
        saved = workflow_diagnostics.reserve(f.run_dir, event, questions, f.session,
                    restrictions=lambda: POLICY, remaining_seconds=120)
        self.assertEqual(saved["status"], "reserved")
        observed = self.observe(f)
        self.assertEqual(observed["capacity"]["diagnostic_reserved"], 2)
        self.assertEqual(observed["capacity"]["available_before_owner_recheck"], 6)
        self.assertEqual(observed["workflow_running_count"], 0)
        self.assertNotIn("reservation_inventory_requires_reconciliation", observed["blockers"])
        # The affected execution is held; global free capacity remains visible
        # for an independent, owner-admitted execution, never this repair.
        self.assertFalse(any(h["action"] in {"prepare-wave", "refill-wave", "arm-task"}
                             for h in observed["suggested_actions"]))
        path = f.run_dir / "repairs/FEAT-001/helpers" / event["event_id"] / "assignments.json"
        altered = read(path)
        altered["assignments"][0]["question"] = "Changed"
        write(path, altered)
        self.assertEqual(dispatch.dispatch_status(f.run_dir, session=f.session)["status"], "unavailable")

    def test_unprepared_and_changed_or_bounded_observations(self):
        f = self.fixture(prepare=False)
        observed = self.observe(f)
        self.assertEqual(observed["executions"][0]["coordinator_status"], "unprepared")
        self.assertIn("preparation_or_planning_required", observed["executions"][0]["blockers"])
        with mock.patch.object(dispatch, "MAX_OUTPUT_BYTES", 32):
            self.assertEqual(dispatch.dispatch_status(f.run_dir, session=f.session)["status"], "unavailable")
        with mock.patch.object(dispatch.Snapshot, "verify", side_effect=WorkflowError("DISPATCH_STATUS_CHANGED", "test")):
            self.assertEqual(dispatch.dispatch_status(f.run_dir, session=f.session)["code"], "DISPATCH_STATUS_CHANGED")
        with mock.patch.object(dispatch, "MAX_RECORDS", 1):
            self.assertEqual(dispatch.dispatch_status(f.run_dir, session=f.session)["status"], "unavailable")

    def test_program_lookahead_is_read_only_and_suppressed_by_run_fence(self):
        from test_workflow_program_discovery import definition
        f = self.fixture(prepare=False)
        program = definition(4)
        program["slices"][2]["depends_on"] = ["SLICE-001"]
        program["slices"][3]["depends_on"] = ["SLICE-002"]
        identity = digest(program)
        write(f.run_dir / "program" / (identity + ".json"), program)
        # Synthetic current input epoch tests the advisory projection only.
        # Admission still independently verifies accepted objective ancestry.
        pointer = f.run_dir / "factory/epoch.json"
        old = read(pointer)["sha256"]
        epoch = read(f.run_dir / "factory/epochs" / (old + ".json"))
        epoch.update(number=epoch["number"] + 1, parent=old)
        epoch["inputs"]["inputs"] = {"program_sha256": identity}
        write(f.run_dir / "factory/epochs" / (digest(epoch) + ".json"), epoch)
        write(pointer, {"sha256": digest(epoch)})
        write(f.run_dir / "delivery/SLICE-001/completion.json", {
            "schema": "workflow/local-delivery-completion-v1", "status": "local-promoted",
            "execution_id": "SLICE-001"})
        before = self.inventory(f.home)
        observed = self.observe(f)
        candidates = observed["program_discovery"]["candidates"]
        self.assertEqual([row["execution_id"] for row in candidates], ["SLICE-002", "SLICE-003", "SLICE-004"])
        self.assertEqual([row["execution_id"] for row in observed["suggested_actions"]
                          if row["action"] == "review-and-register-program-slice"], ["SLICE-002", "SLICE-003"])
        self.assertEqual(candidates[-1]["blockers"], ["dependency_delivery_pending:SLICE-002"])
        self.assertEqual(self.inventory(f.home), before)
        self.assertEqual(observed["cycle"]["next_action"], "advance-planning")
        self.assertFalse(observed["cycle"]["completion_authority"])
        with mock.patch.object(capacity, "_cpu_sample", return_value={"status": "unknown"}):
            pressured = self.observe(f)
        self.assertEqual(pressured["capacity"]["available_before_owner_recheck"], 0)
        self.assertIn("cpu_admission_unavailable", pressured["cycle"]["underfill_reasons"])
        self.assertEqual(pressured["cycle"]["next_action"], "advance-planning")
        runpath = f.run_dir / "run.json"
        write(runpath, dict(read(runpath), fence="steering"))
        fenced = self.observe(f)
        self.assertTrue(all(row["suggested_action"] is None for row in fenced["program_discovery"]["candidates"]))
        self.assertEqual(fenced["cycle"]["next_action"], "respect-run-boundary")
        self.assertFalse(any(row["action"] in {"review-and-register-program-slice", "review-retained-program-slice"}
                             for row in fenced["suggested_actions"]))

    def test_integrated_candidate_does_not_select_historical_failed_wave(self):
        f = self.fixture(1)
        wavepath = engine.wave_path(f.run_dir, "FEAT-001", "WAVE-001")
        wave = read(wavepath)
        write(wavepath, dict(wave, status="failed"))
        historical = wavepath.read_bytes()
        # The recovery owner has integrated a later corrective wave. The
        # observer must project current coordinator state, not replay failure.
        write(engine.wave_path(f.run_dir, "FEAT-001", "WAVE-002"),
              dict(wave, wave_id="WAVE-002", status="done"))
        path = engine.coordinator_path(f.run_dir, "FEAT-001")
        coordinator = read(path)
        coordinator.update(wave_ids=["WAVE-001", "WAVE-002"], active_wave=None)
        for status in ("integrated", "sealed", "promoted", "cleanup"):
            with self.subTest(status=status):
                write(path, dict(coordinator, status=status))
                observed = self.observe(f)
                row = observed["executions"][0]
                self.assertIsNone(row["wave_id"])
                self.assertEqual(row["ready_count"], 0)
                self.assertEqual(row["retained_wave_count_observed"], 2)
                self.assertIn("continue-delivery-gates", [hint["action"] for hint in row["suggested_actions"]])
                self.assertEqual(wavepath.read_bytes(), historical)
        write(path, dict(coordinator, status="integrated", active_wave="WAVE-002"))
        self.assertEqual(dispatch.dispatch_status(f.run_dir, session=f.session)["status"], "unavailable")


if __name__ == "__main__":
    unittest.main()
