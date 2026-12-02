"""Historical effect recovery; native observations are explicit fixture seams."""
import base64
import hashlib
import os
import json
import shutil
import subprocess
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

import workflow_hq as hq
from workflow_state import WorkflowError, digest, read, write


def successor(fixture, name="new-coordinator"):
    run = fixture.run_dir
    record = read(run / "run.json")
    project = Path(record.get("logical_project_root", record["project_root"]))
    hq.continue_project(project, fixture.home, "new-hq")
    hq.observe(run, "new-hq", 1, {"schema": hq.OBSERVATION,
        "session_sha256": record["coordinator_session_sha256"], "status": "incapable",
        "native_session": (hq.current(run)["coordinator_native"]["identity"]
                           if hq.current(run)["coordinator_native"] else fixture.session),
        "source": "codex-native", "evidence_sha256": "c" * 64})
    nonce = hq.arm(run, "new-hq", 1)["launch"]["nonce"]
    hq.bind(run, "new-hq", 1, nonce, name)
    hq.claim(run, fixture.home, name, nonce)


def qualify(fixture, bundle=None):
    from workflow_runtime import build
    run = fixture.run_dir
    bundle = bundle or build(Path(__file__).resolve().parents[2], fixture.home)
    review = "context/verifier-review.json"
    write(run / review, {"schema": "workflow/recovery-verifier-review-v1", "version": bundle["sha256"],
                        "tests": "passed", "compatibility": "passed", "outcome": "passed"})
    hq.qualify_verifier(run, "new-hq", 1, {"version": bundle["sha256"], "review": review})


class RecoveryTests(unittest.TestCase):
    def test_original_author_success_is_closed_without_body_replay(self):
        self.author_terminal(0)

    def test_original_author_nonzero_is_retained_without_body_replay(self):
        self.author_terminal(1)

    def test_unpinned_admitted_history_allows_original_author_closure_without_adoption(self):
        self.author_terminal(0, unpinned=True)

    def author_terminal(self, exit_code, *, unpinned=False):
        import workflow_author_operations as author
        import workflow_author_recovery as recovery
        from test_workflow_author_operations import invocation
        from test_workflow_tdd_authoring import InitialTDDAuthoringTests
        from test_workflow_fixture import fake_author_native
        fake_author_native(self)
        fixture, checkout, _ = InitialTDDAuthoringTests.fixture(self, active_peer=False)
        run, execution = fixture.run_dir, "FEAT-002"
        if unpinned:
            import workflow_execution as engine
            pending = engine.prepare_wave(run, "FEAT-001", "WAVE-001")
            while pending:
                for assignment in pending:
                    fixture.result_start(assignment)
                    fixture.finish(assignment)
                pending = engine.refill_wave(run, "FEAT-001", "WAVE-001")
        (checkout / "tests").mkdir()
        name, data = "tests/test_initial.py", b"def test_contract():\n    assert True\n"
        batch = {"schema": "workflow/initial-tdd-author-batch-v1", "action": "apply", "nonce": "d" * 32,
                 "paths": [name], "changes": {name: {"base64": base64.b64encode(data).decode(),
                     "sha256": hashlib.sha256(data).hexdigest(), "mode": 0o600}}}
        batch_path = run / "context/recovery-batch.json"
        write(batch_path, batch)
        with invocation(run, execution, batch_path, digest(batch)):
            with author.begin(run, execution, batch_path, digest(batch), session=fixture.session) as operation:
                result = author.apply_batch(operation)
        original = {name: (author._root(run) / operation.identity / name).read_bytes()
                    for name in ("intent.json", "body.json", "result.json")}
        producer = run / "continuation/producers/author.py"
        producer.parent.mkdir(parents=True, mode=0o700)
        producer.write_bytes(Path(author.__file__).read_bytes())
        producer.chmod(0o600)
        if unpinned:
            (run / "runtime/current.json").unlink()  # Retained pre-pin fixture state.
            with self.assertRaises(WorkflowError):
                engine._validate_assignment_record(assignment)
        successor(fixture, "failed-recovery-coordinator")
        successor(fixture)
        qualify(fixture)
        with patch.dict(os.environ, {"CODEX_THREAD_ID": "new-coordinator"}):
            with patch.object(author, "apply_batch", side_effect=AssertionError("body replay")):
                with self.assertRaises(WorkflowError):
                    recovery.close(run, operation.identity, {}, producer, session="new-coordinator", generation=3,
                                   failed=exit_code != 0)
                self.assertEqual(author.selection(run)[1]["status"], "body_finished")
                native = {"schema": "fixture/native-terminal", "exit_code": exit_code, "result_sha256": digest(result),
                          "invocation_sha256": digest(operation.intent["invocation"])}
                with patch("workflow_author_native.verify_exec_terminal", return_value=native):
                    receipt = recovery.close(run, operation.identity, {"fixture": "reader-tested-separately"},
                                             producer, session="new-coordinator", generation=3, failed=exit_code != 0)
                    self.assertEqual(author.verify_closed(run, execution, operation.identity), receipt)
                    self.assertEqual(recovery.close(run, operation.identity, {}, producer,
                                                    session="new-coordinator", generation=3, failed=exit_code != 0), receipt)
        self.assertEqual(author.selection(run)[1]["status"], "closed")
        self.assertEqual((checkout / name).read_bytes(), data)
        self.assertEqual(original, {name: (author._root(run) / operation.identity / name).read_bytes()
                                    for name in original})
        inspection = read(author._root(run) / "preflight" / receipt["close_preflight"]["operation_id"] / "intent.json")
        self.assertEqual(inspection["session"], "new-coordinator")
        self.assertNotEqual(inspection["session"], operation.intent["session"])
        if unpinned:
            self.assertFalse((run / "runtime/current.json").exists())
            with self.assertRaises(WorkflowError):
                engine._validate_assignment_record(assignment)

    def test_unpinned_recovery_inventory_rejects_writers_and_resets_its_scope(self):
        from test_workflow_factory_candidates import CandidateAdmissionTests
        from workflow_recovery_drain import recovery_inventory
        import workflow_execution as engine
        import workflow_runtime as runtime
        fixture = CandidateAdmissionTests.fixture(self)
        run = fixture.run_dir
        assignments = engine.prepare_wave(run, "FEAT-001", "WAVE-001")
        pointer = run / "runtime/current.json"
        pointer.unlink()
        with self.assertRaises(WorkflowError):
            recovery_inventory(run)
        self.assertIsNone(runtime._RECORD_INSPECTION.get())
        with self.assertRaises(WorkflowError):
            engine._validate_assignment_record(assignments[0])
        pointer.symlink_to(run / "run.json")
        with self.assertRaises((WorkflowError, OSError)):
            recovery_inventory(run)
        self.assertIsNone(runtime._RECORD_INSPECTION.get())

    def test_issued_worker_drains_under_successor_without_new_dispatch(self):
        from test_workflow_factory_candidates import CandidateAdmissionTests
        import workflow_execution as engine
        from workflow_recovery_drain import drain
        fixture = CandidateAdmissionTests.fixture(self)
        assignments = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        first = assignments[0]
        _, native = fixture.result_start(first)
        from workflow_resources import acquire, active_leases
        acquire(fixture.home, engine.assignment_path(fixture.run_dir, "FEAT-001", "WAVE-001", first["task_id"]), "test-a", native)
        fixture.result_write(first)
        observation = fixture.result_observation(first)
        assignment_path = engine.assignment_path(fixture.run_dir, "FEAT-001", "WAVE-001", first["task_id"])
        before = assignment_path.read_bytes()
        successor(fixture)
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            engine.arm_task(fixture.run_dir, "FEAT-001", "WAVE-001", assignments[1]["task_id"],
                            assignments[1]["assignment_digest"])
        value = {"execution": "FEAT-001", "wave": "WAVE-001", "task": first["task_id"],
                 "worker_result": fixture.result_payload(first), "termination": str(observation),
                 "message": "test: retain issued worker"}
        with patch.dict(os.environ, {"CODEX_THREAD_ID": "new-coordinator"}):
            with self.assertRaisesRegex((WorkflowError, engine.ExecutionError), "qualified recovery verifier"):
                drain(fixture.run_dir, "new-coordinator", 2, value)
            qualify(fixture)
            outcome = drain(fixture.run_dir, "new-coordinator", 2, value)
            self.assertEqual(outcome["status"], "DRAINED")
            self.assertEqual(drain(fixture.run_dir, "new-coordinator", 2, value), outcome)
        self.assertEqual(active_leases(fixture.run_dir), [])
        self.assertEqual(assignment_path.read_bytes(), before)
        self.assertEqual(hq.current(fixture.run_dir)["mode"], "recovering")
        unissued = assignments[1]
        retained = [engine.assignment_path(fixture.run_dir, "FEAT-001", "WAVE-001", unissued["task_id"]),
                    engine.task_path(fixture.run_dir, "FEAT-001", "WAVE-001", unissued["task_id"]),
                    engine.wave_path(fixture.run_dir, "FEAT-001", "WAVE-001")]
        original = {path: path.read_bytes() for path in retained}
        with patch.dict(os.environ, {"CODEX_THREAD_ID": "new-coordinator"}):
            self.assertEqual(hq.finish(fixture.run_dir, "new-coordinator", 2)["status"], "RECOVERY_COMPLETE")
        self.assertEqual(original, {path: path.read_bytes() for path in retained})
        self.assertEqual(hq.current(fixture.run_dir)["mode"], "ready")

    def corrective_worker_drain(self, status):
        from test_workflow_contracts import DirectExecutionTests
        from test_workflow_fixture import seed_validation
        import workflow_execution as engine
        from workflow_recovery_drain import drain
        fixture = DirectExecutionTests()
        fixture.workflow_owner = "agentic-sdlc"
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.addCleanup(fixture.tearDown)
        oracle = "python3 -m unittest tests.test_original_regression"
        fixture.plan.write_text(fixture.plan.read_text().replace(
            "- Rollback or stop conditions: stop on changed scope",
            "- Rollback or stop conditions: stop on changed scope\n"
            f"- Diagnosis: {'d' * 64}\n- Regression oracle: {oracle}", 1))
        seed_validation(fixture.plan)
        fixture.prepare()
        first = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")[0]
        fixture.result_start(first)
        if status == "implemented":
            fixture.result_write(first)
        observation = fixture.result_observation(first)
        payload = fixture.result_payload(first, status)
        if status == "verified_no_change":
            from workflow_worker_results import ingest_result
            from workflow_validation import produce
            ingest_result(fixture.run_dir, "FEAT-001", "WAVE-001", first["task_id"],
                          payload, observation, fixture.session)
            produce(fixture.run_dir, "FEAT-001", "WAVE-001", first["task_id"], session=fixture.session)
        successor(fixture)
        qualify(fixture)
        value = {"execution": "FEAT-001", "wave": "WAVE-001", "task": first["task_id"],
                 "worker_result": payload, "termination": str(observation),
                 "message": "test: retain corrective issued worker"}
        evidence = {"oracle": oracle, "outcome": "passed", "evidence_reference": "evidence/original-oracle.txt"}
        with patch.dict(os.environ, {"CODEX_THREAD_ID": "new-coordinator"}):
            with self.assertRaisesRegex(engine.ExecutionError, "structured regression-oracle evidence"):
                drain(fixture.run_dir, "new-coordinator", 2, value)
            value["regression_oracle_evidence"] = evidence
            outcome = drain(fixture.run_dir, "new-coordinator", 2, value)
            self.assertEqual(outcome["status"], "DRAINED")
            with self.assertRaisesRegex(engine.ExecutionError, "exact original regression oracle"):
                drain(fixture.run_dir, "new-coordinator", 2, {**value, "regression_oracle_evidence": {
                    **evidence, "oracle": "different oracle"}})
        result = read(engine.result_path(fixture.run_dir, "FEAT-001", "WAVE-001", first["task_id"]))
        self.assertEqual(result["regression_oracle_evidence"]["oracle"], oracle)
        self.assertEqual(result["status"], status)

    def test_corrective_implemented_worker_drains_with_exact_oracle(self):
        self.corrective_worker_drain("implemented")

    def test_corrective_no_change_worker_drains_with_exact_oracle(self):
        self.corrective_worker_drain("verified_no_change")

    def test_unissued_allocation_finish_rejects_contradictions_and_replays_without_reallocation(self):
        from test_workflow_contracts import DirectExecutionTests
        from test_workflow_fixture import seed_validation
        import workflow_execution as engine
        from workflow_native_launch import reserve
        fixture = DirectExecutionTests()
        fixture.workflow_owner = "agentic-sdlc"
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.addCleanup(fixture.tearDown)
        fixture.plan.write_text(fixture.plan.read_text().split("### TASK-002")[0])
        from workflow_validation import plan_path
        plan_path(fixture.plan).unlink()
        seed_validation(fixture.plan)
        fixture.prepare()
        assignment, = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        run = fixture.run_dir
        key = ("FEAT-001", "WAVE-001", assignment["task_id"])
        task_path = engine.task_path(run, *key)
        state = read(task_path)
        # Exact arm write cut: the native owner reserved a session but task
        # projection still says never dispatched. Recovery must retain it.
        reserve(run, assignment, "e" * 64)
        successor(fixture)
        qualify(fixture)
        with patch.dict(os.environ, {"CODEX_THREAD_ID": "new-coordinator"}):
            with self.assertRaisesRegex(WorkflowError, "native reservation"):
                hq.finish(run, "new-coordinator", 2)
            (run / "factory/native-launches" / ("e" * 64 + ".json")).unlink()  # Reset disposable fixture only.
            for field, value in (("attempt", 1), ("reserved_native_session_sha256", "e" * 64),
                                 ("heartbeat_sequence", 1), ("finish_intent", {}),
                                 ("worker_session_hash_history", ["e" * 64])):
                with self.subTest(field=field):
                    write(task_path, {**state, field: value})
                    with self.assertRaises((WorkflowError, engine.ExecutionError)):
                        hq.finish(run, "new-coordinator", 2)
                    write(task_path, state)
            for relative, proof in (
                ("factory/sessions/contradiction.json", {"execution_id": key[0], "task_id": key[2]}),
                ("execution/FEAT-001/results/TASK-001.json", {"assignment_digest": assignment["assignment_digest"]}),
                ("task-acceptance/operations/contradiction.json", {"status": "verified", "target": {
                    "assignment_digest": assignment["assignment_digest"]}}),
            ):
                with self.subTest(effect=relative):
                    write(run / relative, proof)
                    with self.assertRaises((WorkflowError, engine.ExecutionError)):
                        hq.finish(run, "new-coordinator", 2)
                    (run / relative).unlink()
            worker = Path(assignment["worktree"])
            (worker / "a.txt").write_text("unexpected effect\n")
            with self.assertRaisesRegex(WorkflowError, "checkout changed"):
                hq.finish(run, "new-coordinator", 2)
            (worker / "a.txt").unlink()
            materialization = run / "execution/FEAT-001/candidate-preservation/materializations" / assignment["assignment_digest"]
            materialization.mkdir(parents=True)
            with self.assertRaisesRegex(WorkflowError, "candidate materialization"):
                hq.finish(run, "new-coordinator", 2)
            materialization.rmdir()
            wave_path = engine.wave_path(run, *key[:2])
            wave = read(wave_path)
            assignment_path = engine.assignment_path(run, *key)
            assignment_bytes = assignment_path.read_bytes()
            assignment_path.unlink()
            write(task_path, {**state, "status": "planned", "assignment_digest": None})
            write(wave_path, {**wave, "active_task_ids": [], "ready_task_ids": [key[2]]})
            with self.assertRaisesRegex(WorkflowError, "partial preparation"):
                hq.finish(run, "new-coordinator", 2)
            assignment_path.write_bytes(assignment_bytes)
            assignment_path.chmod(0o600)
            write(wave_path, wave)
            write(task_path, state)
            with patch("workflow_resources.active_leases", return_value=[{"assignment_digest": assignment["assignment_digest"]}]):
                with self.assertRaises(WorkflowError):
                    hq.finish(run, "new-coordinator", 2)
            # Ordinary quiescence stays strict, even for this proven allocation.
            with self.assertRaisesRegex(WorkflowError, "outstanding workers"):
                hq.objectives._writers_quiescent(run)
            protected = [task_path, engine.assignment_path(run, *key), engine.wave_path(run, *key[:2]),
                         run / "resource-reservations/FEAT-001-WAVE-001.json"]
            original = {path: path.read_bytes() for path in protected}
            original_write = hq.write
            def interrupted(path, value, **kwargs):
                if path == hq.path(run) and value.get("mode") == "ready":
                    raise OSError("injected finish publication cut")
                return original_write(path, value, **kwargs)
            with patch.object(hq, "write", side_effect=interrupted):
                with self.assertRaisesRegex(OSError, "publication cut"):
                    hq.finish(run, "new-coordinator", 2)
            self.assertEqual(hq.current(run)["mode"], "recovering")
            self.assertEqual(hq.finish(run, "new-coordinator", 2)["status"], "RECOVERY_COMPLETE")
            self.assertEqual(original, {path: path.read_bytes() for path in protected})

    def test_changed_verifier_drains_original_bundle_and_prestart_claim(self):
        from test_workflow_contracts import DirectExecutionTests
        import workflow_execution as engine
        from workflow_runtime import build, binding
        fixture = DirectExecutionTests()
        fixture.workflow_owner = "agentic-sdlc"
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.addCleanup(fixture.tearDown)
        fixture.prepare()
        engine.seal_tdd_base(fixture.run_dir, "FEAT-001", "test: issued basis")
        assignment, peer = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        args = (fixture.run_dir, "FEAT-001", "WAVE-001", assignment["task_id"], assignment["assignment_digest"])
        engine.arm_task(*args)
        fixture.result_start(peer)
        peer_path = engine.task_path(fixture.run_dir, "FEAT-001", "WAVE-001", peer["task_id"])
        peer_before = peer_path.read_bytes()
        original = binding(fixture.run_dir)
        copied = fixture.home / "verifier-source"
        shutil.copytree(Path(__file__).resolve().parents[2], copied,
                        ignore=shutil.ignore_patterns("__pycache__", ".git", "node_modules"))
        helper = copied / "worktree/scripts/workflow_execution.py"
        helper.write_text(helper.read_text() + "\n# Distinct qualified verifier fixture.\n")
        bundle = build(copied, fixture.home)
        # Installed/new HQ code must inventory both historical workers before
        # one starts, without treating its own helper path as their producer.
        record = read(fixture.run_dir / "run.json")
        hq.continue_project(Path(record.get("logical_project_root", record["project_root"])), fixture.home, "new-hq")
        evidence = fixture.run_dir / "context/native-observation.json"
        write(evidence, {"schema": hq.OBSERVATION, "session_sha256": record["coordinator_session_sha256"],
                        "native_session": fixture.session,
                        "status": "incapable", "source": "codex-native", "evidence_sha256": "e" * 64})
        observed = subprocess.run([sys.executable, "-B", str(Path(bundle["catalog"]) / "worktree/scripts/workflow_intake.py"),
            "--owner", "agentic-sdlc", "hq-observe", "--run-dir", str(fixture.run_dir),
            "--generation", "1", "--candidate", str(evidence)], capture_output=True, text=True,
            env={**os.environ, "CODEX_THREAD_ID": "new-hq"})
        self.assertEqual(observed.returncode, 0, observed.stdout + observed.stderr)
        nonce = hq.arm(fixture.run_dir, "new-hq", 1)["launch"]["nonce"]
        hq.bind(fixture.run_dir, "new-hq", 1, nonce, "new-coordinator")
        hq.claim(fixture.run_dir, fixture.home, "new-coordinator", nonce)
        engine.start_task(*args, "issued-worker", Path(assignment["scope_cwd"]))
        fixture.result_write(assignment)
        observation = fixture.result_observation(assignment, session="new-coordinator")
        qualify(fixture, bundle)
        candidate = fixture.run_dir / "context/drain.json"
        write(candidate, {"execution": "FEAT-001", "wave": "WAVE-001", "task": assignment["task_id"],
            "worker_result": fixture.result_payload(assignment), "termination": str(observation),
            "message": "test: historical producer bundle"})
        result = subprocess.run([sys.executable, "-B", str(Path(bundle["catalog"]) / "worktree/scripts/workflow_intake.py"),
            "--owner", "agentic-sdlc", "recovery-drain", "--run-dir", str(fixture.run_dir),
            "--generation", "2", "--candidate", str(candidate)], capture_output=True, text=True,
            env={**os.environ, "CODEX_THREAD_ID": "new-coordinator"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "DRAINED")
        self.assertEqual(binding(fixture.run_dir), original)
        self.assertEqual(peer_path.read_bytes(), peer_before)


if __name__ == "__main__":
    unittest.main()
