"""Real-Git writer-claim tests; native identities/capacity remain fixture-owned."""
from pathlib import Path
from dataclasses import replace
import unittest
from unittest import mock

import test_workflow_factory_candidates as candidates
import workflow_execution as engine
import workflow_task_claims as claims
import workflow_projects as projects
from test_workflow_execution import capacity_fixture
from workflow_state import WorkflowError, read, write


class TaskClaimTests(unittest.TestCase):
    fixture = candidates.CandidateAdmissionTests.fixture
    next_plan = candidates.CandidateAdmissionTests.next_plan

    def legacy_fixture(self):
        import test_workflow_execution
        fixture = test_workflow_execution.GitLifecycleTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.addCleanup(fixture.tearDown)
        return fixture

    def second(self, fixture, claim, *, domain=None):
        from test_workflow_fixture import prepare_execution, seed_readiness
        plan = self.next_plan(fixture, claim)
        if domain:
            plan.write_text(plan.read_text().replace("runtime:independent", domain))
        seed_readiness(fixture.run_dir, "FEAT-002", plan, session=fixture.session)
        result = prepare_execution(fixture.run_dir, fixture.project, "FEAT-002", plan, 4, session=fixture.session)
        engine.seal_tdd_base(fixture.run_dir, "FEAT-002", "test: synthetic native admission base")
        return result

    def test_candidate_overlap_admits_but_only_current_task_conflicts_block(self):
        fixture = self.fixture()
        first = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        self.assertTrue(first)
        second = self.second(fixture, "a.txt")
        self.assertTrue(Path(second["integration_worktree"]).exists())
        self.assertEqual(engine.prepare_wave(fixture.run_dir, "FEAT-002", "WAVE-001"), [])
        self.assertFalse(engine.assignment_path(fixture.run_dir, "FEAT-002", "WAVE-001", "TASK-001").exists())
        self.assertFalse((fixture.run_dir / "worktrees/FEAT-002/waves/WAVE-001/TASK-001").exists())
        self.assertEqual(read(engine.wave_path(fixture.run_dir, "FEAT-002", "WAVE-001"))["ready_task_ids"], ["TASK-001"])

    def test_future_conflict_does_not_block_disjoint_current_writer(self):
        fixture = self.fixture()
        write(fixture.run_dir / "host-capacity.json", capacity_fixture(fixture.run_dir, 1))
        first = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        self.assertEqual([item["task_id"] for item in first], ["TASK-001"])
        self.second(fixture, "c.txt")
        write(fixture.run_dir / "host-capacity.json", capacity_fixture(fixture.run_dir, 2))
        second = engine.prepare_wave(fixture.run_dir, "FEAT-002", "WAVE-001")
        self.assertEqual(len(second), 1)
        self.assertEqual(second[0]["write_claims"], [{"kind": "exact", "path": "c.txt"}])
        self.assertEqual(read(engine.wave_path(fixture.run_dir, "FEAT-001", "WAVE-001"))["ready_task_ids"], ["TASK-002", "TASK-003"])
        claims.require_writer(fixture.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        claims.require_writer(fixture.run_dir, "FEAT-002", "WAVE-001", "TASK-001")

    def test_migration_singleton_stays_exclusive(self):
        fixture = self.fixture()
        engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        self.second(fixture, "x.txt", domain="migration:schema")
        self.assertEqual(engine.prepare_wave(fixture.run_dir, "FEAT-002", "WAVE-001"), [])

    def test_registry_only_crash_replays_before_new_allocation(self):
        fixture = self.fixture()
        self.second(fixture, "x.txt")
        original = projects.reserve_resources
        def cut(run, kind, identities, **kwargs):
            result = original(run, kind, identities, **kwargs)
            if kind == "workers":
                raise RuntimeError("crash after registry reservation")
            return result
        with mock.patch.object(projects, "reserve_resources", side_effect=cut), self.assertRaisesRegex(RuntimeError, "registry"):
            engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        task_map, active, reserved, _ = claims.inventory(fixture.run_dir)
        self.assertFalse(active)
        self.assertEqual(set(task_map), reserved)
        self.assertTrue(reserved)
        with self.assertRaisesRegex((engine.ExecutionError, WorkflowError), "reconcile interrupted"):
            engine.prepare_wave(fixture.run_dir, "FEAT-002", "WAVE-001")
        self.assertFalse(engine.assignment_path(fixture.run_dir, "FEAT-002", "WAVE-001", "TASK-001").exists())
        replay = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        self.assertEqual({("FEAT-001", "WAVE-001", item["task_id"]) for item in replay}, reserved)
        self.assertEqual(claims.inventory(fixture.run_dir)[1], reserved)

    def test_wave_publication_crash_preserves_claims_and_replays(self):
        fixture = self.fixture()
        original = engine._save_coordinator
        def cut(run, execution, value):
            original(run, execution, value)
            if value["status"] == "waves_running":
                raise RuntimeError("crash after wave publication")
        with mock.patch.object(engine, "_save_coordinator", side_effect=cut), self.assertRaisesRegex(RuntimeError, "wave"):
            engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        before = set(claims.inventory(fixture.run_dir)[0])
        replay = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        self.assertEqual({("FEAT-001", "WAVE-001", item["task_id"]) for item in replay}, before)

    def test_assignment_publication_crash_restores_exact_task_state(self):
        fixture = self.fixture()
        original = engine.write_json_atomic
        def cut(path, value):
            if path == engine.task_path(fixture.run_dir, "FEAT-001", "WAVE-001", "TASK-001") and value.get("status") == "assigned":
                raise RuntimeError("crash after assignment publication")
            original(path, value)
        with mock.patch.object(engine, "write_json_atomic", side_effect=cut), self.assertRaisesRegex(RuntimeError, "assignment"):
            engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        path = engine.assignment_path(fixture.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        before = path.read_bytes()
        replay = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        self.assertEqual(path.read_bytes(), before)
        task = read(engine.task_path(fixture.run_dir, "FEAT-001", "WAVE-001", "TASK-001"))
        self.assertEqual(task["status"], "assigned")
        self.assertEqual(task["assignment_digest"], read(path)["assignment_digest"])
        fixture.result_start(next(item for item in replay if item["task_id"] == "TASK-001"))

    def test_admitted_registry_residue_blocks_until_ordinary_release(self):
        fixture = self.fixture()
        first = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")[0]
        fixture.result_start(first)
        fixture.finish(first, admit=False)
        termination = engine.execution_dir(fixture.run_dir, "FEAT-001") / "terminations/TASK-001.json"
        self.second(fixture, "a.txt")
        with mock.patch.object(projects, "release_resources", side_effect=RuntimeError("release crash")), self.assertRaisesRegex(RuntimeError, "release"):
            engine.admit_task(fixture.run_dir, "FEAT-001", "WAVE-001", "TASK-001", termination)
        key = ("FEAT-001", "WAVE-001", "TASK-001")
        task_map, active, reserved, _ = claims.inventory(fixture.run_dir)
        self.assertNotIn(key, active)
        self.assertIn(key, reserved)
        self.assertIn(key, task_map)
        self.assertEqual(engine.prepare_wave(fixture.run_dir, "FEAT-002", "WAVE-001"), [])
        engine.admit_task(fixture.run_dir, "FEAT-001", "WAVE-001", "TASK-001", termination)
        self.assertNotIn(key, claims.inventory(fixture.run_dir)[0])
        self.assertTrue(Path(first["worktree"]).exists())
        second = engine.prepare_wave(fixture.run_dir, "FEAT-002", "WAVE-001")
        self.assertEqual(len(second), 1)

    def test_unknown_foreign_missing_and_drifted_claim_records_deny(self):
        fixture = self.fixture()
        first = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")[0]
        registry, original_registry = projects._capacity(fixture.home)
        changed = read(registry)
        changed["runs"][str(fixture.run_dir)]["workers"].append("FEAT-999/WAVE-001/TASK-001")
        write(registry, changed)
        with self.assertRaisesRegex((engine.ExecutionError, WorkflowError), "unknown owner"):
            claims.inventory(fixture.run_dir)
        write(registry, original_registry)
        assignment_path = engine.assignment_path(fixture.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        original_assignment = assignment_path.read_bytes()
        foreign = read(assignment_path)
        foreign["execution_id"] = "FEAT-999"
        write(assignment_path, foreign)
        with self.assertRaisesRegex((engine.ExecutionError, WorkflowError), "foreign"):
            claims.inventory(fixture.run_dir)
        assignment_path.unlink()
        with self.assertRaisesRegex((engine.ExecutionError, WorkflowError), "lost its assignment"):
            claims.inventory(fixture.run_dir)
        assignment_path.write_bytes(original_assignment)
        assignment_path.chmod(0o600)
        fixture.plan.write_text(fixture.plan.read_text() + "\nchanged\n")
        with self.assertRaisesRegex((engine.ExecutionError, WorkflowError), "frozen plan changed"):
            claims.require_writer(fixture.run_dir, "FEAT-001", "WAVE-001", first["task_id"])

    def test_conflicting_reserved_peer_denies_every_writer_entry_and_self_replay(self):
        fixture = self.fixture()
        first = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")[0]
        self.second(fixture, "a.txt")
        from workflow_capacity import reserve_wave
        coordinator = read(engine.coordinator_path(fixture.run_dir, "FEAT-002"))
        reserve_wave(fixture.run_dir, Path(coordinator["git_root"]), "FEAT-002", "WAVE-001", ["TASK-001"])
        registry, value = projects._capacity(fixture.home)
        value["runs"][str(fixture.run_dir)]["workers"].append("FEAT-002/WAVE-001/TASK-001")
        write(registry, value)  # Inject the interrupted reservation, not a running native writer.
        args = (fixture.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        task_path = engine.task_path(*args)
        before = task_path.read_bytes()
        operations = (
            lambda: engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001"),
            lambda: engine.arm_task(*args, first["assignment_digest"]),
            lambda: engine.start_task(*args, first["assignment_digest"], "new-native", Path(first["scope_cwd"])),
            lambda: engine.recover_task(*args, "new-native", Path(first["scope_cwd"]), expected_attempt=1, confirmed_stopped=True),
        )
        for operation in operations:
            with self.subTest(operation=operation), self.assertRaisesRegex((engine.ExecutionError, WorkflowError), "conflicts"):
                operation()
            self.assertEqual(task_path.read_bytes(), before)

    def test_missing_wave_reservation_cannot_be_recreated_from_registry(self):
        fixture = self.fixture()
        engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        path = fixture.run_dir / "resource-reservations/FEAT-001-WAVE-001.json"
        original = path.read_bytes()
        path.unlink()
        with self.assertRaisesRegex((engine.ExecutionError, WorkflowError), "wave reservation"):
            claims.inventory(fixture.run_dir)
        path.write_bytes(original)
        path.chmod(0o600)
        claims.inventory(fixture.run_dir)

    def test_lone_frozen_unknown_task_keeps_serialized_behavior(self):
        fixture = self.legacy_fixture()
        fixture.plan.write_text(fixture.plan.read_text().replace("exact: src/a.py", "unknown", 1))
        fixture.prepare()
        engine.seal_tdd_base(fixture.run_dir, "FEAT-001", "test: synthetic native admission base")
        assignments = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        self.assertEqual([item["task_id"] for item in assignments], ["TASK-001"])
        self.assertEqual(assignments[0]["write_claims"], [])
        self.assertFalse(claims.inventory(fixture.run_dir)[0][("FEAT-001", "WAVE-001", "TASK-001")].ownership_complete)

    def test_nonshared_missing_wave_or_membership_cannot_hide_assigned_peer(self):
        fixture = self.legacy_fixture()
        fixture.prepare()
        engine.seal_tdd_base(fixture.run_dir, "FEAT-001", "test: synthetic native admission base")
        engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        self.assertFalse(read(fixture.run_dir / "run.json").get("shared_admission"))
        path = engine.wave_path(fixture.run_dir, "FEAT-001", "WAVE-001")
        original = path.read_bytes()
        for corruption in ("missing", "removed", "moved-ready"):
            with self.subTest(corruption=corruption):
                path.write_bytes(original)
                path.chmod(0o600)
                if corruption == "missing":
                    path.unlink()
                else:
                    state = read(path)
                    if corruption == "moved-ready":
                        state["ready_task_ids"].extend(state["active_task_ids"])
                    state["active_task_ids"].clear()
                    write(path, state)
                with self.assertRaises((engine.ExecutionError, WorkflowError)):
                    claims.inventory(fixture.run_dir)
        path.write_bytes(original)
        path.chmod(0o600)
        claims.inventory(fixture.run_dir)

    def test_new_selection_denies_a_conflicting_pair_before_reservation(self):
        import test_workflow_execution
        first = engine.parse_locked_plan(test_workflow_execution.PLAN)[0]
        second = replace(first, task_id="TASK-002", position=2)
        snapshot = ({}, set(), set(), {("FEAT-001", "WAVE-001"): ({}, {})})
        with mock.patch.object(claims, "inventory", return_value=snapshot), \
                mock.patch.object(claims, "_task", side_effect=[(first, {}), (second, {})]), \
                self.assertRaisesRegex(WorkflowError, "selected task claims"):
            claims.select(Path("/unused"), "FEAT-001", "WAVE-001", ["TASK-001", "TASK-002"])

    def test_shared_worker_lost_physical_reservation_blocks_entry(self):
        fixture = self.fixture()
        first = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")[0]
        registry, value = projects._capacity(fixture.home)
        value["runs"][str(fixture.run_dir)]["worktrees"].remove("FEAT-001/WAVE-001/TASK-001")
        write(registry, value)
        path = engine.task_path(fixture.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        before = path.read_bytes()
        with self.assertRaises((engine.ExecutionError, WorkflowError)):
            engine.arm_task(fixture.run_dir, "FEAT-001", "WAVE-001", "TASK-001", first["assignment_digest"],
                            next_session_sha256="a" * 64)
        self.assertEqual(path.read_bytes(), before)

    def test_conflict_wait_keeps_existing_wave_refillable(self):
        from test_workflow_contracts import DirectExecutionTests
        from test_workflow_fixture import seed_validation
        from workflow_task_acceptance import policy_path
        from workflow_validation import plan_path
        original = DirectExecutionTests.prepare
        def prepare_two(fixture):
            fixture.plan.write_text(fixture.plan.read_text().split("### TASK-003")[0])
            policy_path(fixture.plan).unlink()
            plan_path(fixture.plan).unlink()
            seed_validation(fixture.plan)
            return original(fixture)
        with mock.patch.object(DirectExecutionTests, "prepare", prepare_two):
            fixture = self.fixture()
        write(fixture.run_dir / "host-capacity.json", capacity_fixture(fixture.run_dir, 1))
        first = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")[0]
        fixture.result_start(first)
        self.second(fixture, "b.txt")
        write(fixture.run_dir / "host-capacity.json", capacity_fixture(fixture.run_dir, 2))
        engine.prepare_wave(fixture.run_dir, "FEAT-002", "WAVE-001")
        fixture.finish(first)
        for _ in range(2):
            self.assertEqual(engine.refill_wave(fixture.run_dir, "FEAT-001", "WAVE-001"), [])
            wave = read(engine.wave_path(fixture.run_dir, "FEAT-001", "WAVE-001"))
            self.assertEqual(wave["status"], "running")
            self.assertEqual(wave["ready_task_ids"], ["TASK-002"])


class SupportClaimTests(unittest.TestCase):
    """Actual support recovery; native identity and helper hashes are fixture seams."""

    def recovered(self):
        from test_workflow_support_revision import SupportRevisionTests
        from test_workflow_fixture import phase_checkpoint
        from workflow_phase import current
        owner = SupportRevisionTests()
        self.addCleanup(owner.doCleanups)
        fx = owner.fixture()
        f, original, blocked, _, _, _, _ = fx
        original_path = engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        preserved = {original_path: original_path.read_bytes(), blocked: blocked.read_bytes()}
        revision = owner.authorize(fx)
        selected_path = engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        selected = read(selected_path)
        state = current(f.run_dir, "FEAT-001")
        state["fingerprint_ids"] = ["basis:sha256:" + revision["basis_sha256"] if value.startswith("basis:") else value
                                    for value in state["fingerprint_ids"]]
        phase_checkpoint(f.run_dir, state)
        engine.recover_task(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", "fresh-native-helper",
                            Path(selected["scope_cwd"]), expected_attempt=1, confirmed_stopped=True)
        return f, original, selected, selected_path, revision, preserved

    def admitted(self):
        import workflow_task_acceptance as acceptance
        f, original, selected, selected_path, revision, preserved = self.recovered()
        self.assertEqual(acceptance.produce(selected_path, "fresh-native-helper")["outcome"], "passed")
        receipt, observed, _ = f.result_ingest(selected)
        f.result_finish(selected, receipt, observed)
        engine.admit_task(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", observed)
        return f, original, selected, selected_path, revision, preserved

    def test_support_recovery_then_admission_retains_original_assignment_provenance(self):
        f, original, selected, _, _, preserved = self.admitted()
        state = read(engine.task_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"))
        admission = read(engine.execution_dir(f.run_dir, "FEAT-001") / "admissions/TASK-001.json")
        self.assertEqual(state["assignment_digest"], original["assignment_digest"])
        self.assertNotEqual(state["assignment_digest"], selected["assignment_digest"])
        self.assertEqual(admission["assignment_digest"], selected["assignment_digest"])
        with mock.patch.object(engine, "_assert_current_assignment", side_effect=AssertionError("live basis read")), \
                mock.patch.object(engine, "_verify_execution_objective_impact", side_effect=AssertionError("live basis read")):
            self.assertEqual(claims.inventory(f.run_dir)[:3], ({}, set(), set()))
        for path, raw in preserved.items():
            self.assertEqual(path.read_bytes(), raw)


    def test_active_support_claim_validates_exact_published_ancestry(self):
        import workflow_support_revision as support
        f, original, selected, _, revision, preserved = self.recovered()
        key = ("FEAT-001", "WAVE-001", "TASK-001")
        self.assertNotEqual(original["assignment_digest"], selected["assignment_digest"])
        claims.require_writer(f.run_dir, *key)
        published = support._root(f.run_dir, key[0]) / revision["revision_id"] / "published.json"
        raw = published.read_bytes()
        published.unlink()
        with self.assertRaises(FileNotFoundError):
            claims.require_writer(f.run_dir, *key)
        published.write_bytes(raw)
        published.chmod(0o600)
        claims.require_writer(f.run_dir, *key)
        for path, value in preserved.items():
            self.assertEqual(path.read_bytes(), value)

    def test_baseline_claim_follows_immediate_helper_predecessor_not_result_issuer(self):
        import workflow_support_revision as support
        f, original, selected, previous_path, _, _ = self.recovered()
        key = ("FEAT-001", "WAVE-001", "TASK-001")
        state = read(engine.task_path(f.run_dir, *key))
        prior_proof = support.revision_for_path(f.run_dir, key[0], previous_path)
        original_path = engine.execution_dir(f.run_dir, key[0]) / "assignments/WAVE-001/TASK-001.json"
        member = "a" * 64
        baseline_path = engine.execution_dir(f.run_dir, key[0]) / "baseline-revisions" / member / "assignment.json"
        write(baseline_path, selected)
        # Typed owner responses are fixture seams; this tests ancestry traversal,
        # not baseline publication or authorization of a new worker attempt.
        receipt = {"schema": "workflow/baseline-member-v1", "kind": "stopped-baseline", "revision_id": member,
                   "old_assignment_path": str(original_path), "previous_assignment_path": str(previous_path)}
        proofs = {baseline_path: (receipt, original, selected), previous_path: prior_proof}
        calls = []
        def published_revision(run, execution, path):
            self.assertEqual((run, execution), (f.run_dir, key[0]))
            calls.append(path)
            if path not in proofs:
                raise WorkflowError("RECOVERY_REQUIRED", "unowned revision path")
            return proofs[path]
        with mock.patch.object(engine, "assignment_path", return_value=baseline_path), \
                mock.patch.object(support, "revision_for_path", side_effect=published_revision):
            self.assertEqual(claims._assignment(f.run_dir, key, state), selected)
            self.assertEqual(calls, [baseline_path, previous_path])
            previous = previous_path.read_bytes()
            write(previous_path, {**selected, "assignment_digest": "0" * 64})
            with self.assertRaisesRegex(WorkflowError, "publication changed"):
                claims._assignment(f.run_dir, key, state)
            previous_path.write_bytes(previous)
            previous_path.chmod(0o600)
            receipt["previous_assignment_path"] = str(baseline_path)
            with self.assertRaisesRegex(WorkflowError, "cyclic"):
                claims._assignment(f.run_dir, key, state)
            receipt["previous_assignment_path"] = str(f.run_dir / "foreign.json")
            write(f.run_dir / "foreign.json", selected)
            with self.assertRaisesRegex(WorkflowError, "unowned revision"):
                claims._assignment(f.run_dir, key, state)

    def test_admitted_support_history_missing_foreign_cycle_and_result_drift_deny(self):
        import workflow_support_revision as support
        from workflow_state import digest
        f, original, selected, selected_path, revision, preserved = self.admitted()
        key = ("FEAT-001", "WAVE-001", "TASK-001")
        pointer = support._pointer(f.run_dir, *key)
        root = support._root(f.run_dir, key[0]) / revision["revision_id"]
        receipt_path, published = root / "receipt.json", root / "published.json"
        task = engine.task_path(f.run_dir, *key)
        result = engine.result_path(f.run_dir, *key)
        admission = engine.execution_dir(f.run_dir, key[0]) / "admissions/TASK-001.json"
        paths = [pointer, receipt_path, published, task, result, admission, selected_path, *preserved]
        before = {path: path.read_bytes() for path in paths}
        def reseal_receipt(value):
            value["receipt_sha256"] = digest({k: v for k, v in value.items() if k != "receipt_sha256"})
            write(receipt_path, value)
            write(pointer, {**read(pointer), "receipt_sha256": value["receipt_sha256"]})
            write(published, {"receipt_sha256": value["receipt_sha256"]})
        for corruption in ("missing-pointer", "missing-receipt", "foreign-receipt", "changed-receipt", "cycle",
                           "task-origin", "result-hash", "result-context", "result-attempt", "result-basis", "result-owner",
                           "admission-assignment", "admission-basis"):
            with self.subTest(corruption=corruption):
                for path, raw in before.items():
                    path.write_bytes(raw)
                    path.chmod(0o600)
                if corruption.startswith("missing-"):
                    (pointer if corruption == "missing-pointer" else receipt_path).unlink()
                elif corruption in {"foreign-receipt", "changed-receipt", "cycle"}:
                    value = read(receipt_path)
                    if corruption == "foreign-receipt":
                        value["execution_id"] = "FEAT-999"
                    elif corruption == "changed-receipt":
                        value["old_assignment_sha256"] = "f" * 64
                    else:
                        value.update(old_assignment_path=str(selected_path),
                                     old_assignment_sha256=value["new_assignment_sha256"],
                                     old_basis_sha256=value["new_basis_sha256"])
                    reseal_receipt(value)
                elif corruption == "task-origin":
                    write(task, {**read(task), "assignment_digest": selected["assignment_digest"]})
                elif corruption.startswith("result-"):
                    field, value = {"result-hash": ("summary", "tampered"), "result-context": ("wave_id", "WAVE-999"),
                                    "result-attempt": ("attempt", 1), "result-basis": ("basis_sha256", original["basis_sha256"]),
                                    "result-owner": ("owner", "implement")}[corruption]
                    record = {**read(result), field: value}
                    if corruption != "result-hash":
                        record["result_digest"] = engine.sha256_json({k: v for k, v in record.items() if k != "result_digest"})
                        write(task, {**read(task), "result_digest": record["result_digest"]})
                        write(admission, {**read(admission), "result_digest": record["result_digest"]})
                    write(result, record)
                else:
                    field = "assignment_digest" if corruption == "admission-assignment" else "basis_sha256"
                    write(admission, {**read(admission), field: original[field]})
                errors = (FileNotFoundError,) if corruption == "missing-receipt" else (WorkflowError, engine.ExecutionError)
                with self.assertRaises(errors):
                    claims.inventory(f.run_dir)
        for path, raw in before.items():
            path.write_bytes(raw)
            path.chmod(0o600)
        self.assertEqual(claims.inventory(f.run_dir)[:3], ({}, set(), set()))
        for path, raw in preserved.items():
            self.assertEqual(path.read_bytes(), raw)


if __name__ == "__main__":
    unittest.main()
