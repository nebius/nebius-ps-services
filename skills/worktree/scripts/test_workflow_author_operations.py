"""Owner custody controls; native transcript authentication has its own suite.

The lifecycle fixture uses real Git, actual owned groups and real macOS birth
observations. Only the already independently qualified terminal-reader boundary
is substituted in the one positive close; it grants no product acceptance.
"""
from contextlib import contextmanager
from dataclasses import replace
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import workflow_author_operations as owner
import workflow_execution as engine
from workflow_state import WorkflowError, digest, read, write


class AuthorDataTests(unittest.TestCase):
    def test_data_subject_has_exact_sealed_claims_and_canonical_peer_conflicts(self):
        run = Path("/synthetic-private-run")
        batch = {"action": "apply", "paths": ["tests/test_initial.py"]}
        subject = owner._data_subject(run, "FEAT-002", batch)
        allowed = (engine.WriteClaim("prefix", "tests"),)
        self.assertEqual(owner._subject_claims(subject, run, "FEAT-002", allowed),
                         (engine.WriteClaim("exact", "tests/test_initial.py"),))
        for changed in (replace(subject, run=Path("/foreign")), replace(subject, execution="FEAT-003"),
                        replace(subject, seal=object()), replace(subject, action="runtime"),
                        replace(subject, paths=("src/runtime.py",))):
            with self.subTest(subject=changed), self.assertRaises(WorkflowError):
                owner._subject_claims(changed, run, "FEAT-002", allowed)
        with self.assertRaises(WorkflowError):
            owner._subject_claims({"paths": batch["paths"]}, run, "FEAT-002", allowed)

    def test_subject_subclass_cannot_borrow_the_canonical_seal(self):
        class ForeignSubject(owner._DataSubject):
            pass
        run = Path("/synthetic-private-run")
        subject = ForeignSubject(run, "FEAT-002", "a" * 64, "apply",
                                 ("tests/test_initial.py",), owner._SEAL)
        with self.assertRaisesRegex(WorkflowError, "foreign or unbound"):
            owner._subject_claims(subject, run, "FEAT-002",
                                  (engine.WriteClaim("prefix", "tests"),))

    def test_exact_publication_and_drift_no_command(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            root.chmod(0o700)
            target = root / "test_data.py"
            replacement = {"base64": base64.b64encode(b"new\n").decode(),
                           "sha256": hashlib.sha256(b"new\n").hexdigest(), "mode": 0o600}
            with patch("subprocess.Popen", side_effect=AssertionError("data body spawned a child")):
                owner._publish_data(root, target.name, None, replacement)
                self.assertEqual(target.read_bytes(), b"new\n")
                with self.assertRaises(WorkflowError):
                    owner._publish_data(root, target.name, None, replacement)
            self.assertEqual(target.read_bytes(), b"new\n")
            alias = root / "alias.py"
            alias.symlink_to(target)
            with self.assertRaises(WorkflowError):
                owner._publish_data(root, alias.name, None, replacement)

    def test_foreign_candidate_and_index_are_never_batch_effects(self):
        before = {"head": "a", "index_sha256": "b", "files": {"other": {"sha256": "c"}},
                  "targets": {"selected": None}}
        owner._preserved_candidate(before, before, {"changes": {"selected": {}}})
        for field, value in (("head", "new"), ("index_sha256", "new"),
                             ("files", {}), ("files", {"other": {"sha256": "new"}})):
            with self.subTest(field=field), self.assertRaises(WorkflowError):
                owner._preserved_candidate(before, {**before, field: value}, {"changes": {"selected": {}}})

    def test_unknown_child_membership_and_birth_deny(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary).resolve()
            run.chmod(0o700)
            identity = "a" * 64
            directory = run / "author-operations/preflight" / identity / "children"
            row = {"schema": "workflow/author-preflight-child-v1", "operation_id": identity,
                   "sequence": 1, "status": "planned", "identity": None, "commands": []}
            path = directory / (digest({"operation_id": identity, "sequence": 1}) + ".json")
            write(path, row)
            with self.assertRaises(WorkflowError):
                owner._guard_preflights(run)
            row.update(status="quiescent", identity={"pid": 1, "boot_id": "fixture", "start_identity": "fixture"})
            write(path, row)
            owner._guard_preflights(run)
            write(directory / "extra.json", row)
            with self.assertRaises(WorkflowError):
                owner._guard_preflights(run)


@contextmanager
def invocation(run, execution, path, fingerprint):
    """Fixture-native coordinator with the exact production command/cwd."""
    argv = [str(Path(owner.__file__).resolve()), "run", "--run-dir", str(run),
            "--execution", execution, "--batch", str(path), "--batch-sha256", fingerprint]
    previous = Path.cwd()
    os.chdir(run)
    try:
        with patch.object(sys, "argv", argv):
            yield
    finally:
        os.chdir(previous)


class AuthorPreflightTests(unittest.TestCase):
    def recorder(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        run = Path(temporary.name).resolve()
        run.chmod(0o700)
        identity = "d" * 64
        root = run / "author-operations/preflight" / identity
        authority = SimpleNamespace(run_dir=run, operation_id=identity, root=root, check=lambda: None)
        authority.record = lambda name, value, **kwargs: write(root / name, value, **kwargs)
        recorder = owner._PreflightRecorder(authority)
        child = recorder.prepare_anchor()
        # Unit seam only. The history fixture below obtains actual OS birth
        # evidence and closes the original owned group through its real owner.
        row = recorder._read(child)
        recorder._write(child, {**row, "status": "running", "identity": {
            "pid": 1, "boot_id": "synthetic-unit-birth", "start_identity": "synthetic-unit-birth"}})
        return run, recorder, child

    def test_exact_ancestry_grammar_and_ordinary_inspection(self):
        run, recorder, child = self.recorder()
        for argv in (["git", "merge-base", "--is-ancestor", "a" * 40, "b" * 40],
                     ["git", "-C", str(run), "merge-base", "--is-ancestor", "0" * 40, "f" * 40],
                     ["git", "rev-parse", "HEAD"]):
            index = recorder.command(child, argv, run)
            self.assertEqual(recorder._read(child)["commands"][index], {
                "argv_sha256": digest(argv), "cwd": str(run), "status": "running", "result": None})

    def test_rejected_grammar_retains_only_bounded_nonexecution_record(self):
        cases = (["--is-ancestor", "HEAD", "b" * 40],
                 ["--is-ancestor", "A" * 40, "b" * 40],
                 ["--is-ancestor", "a" * 39, "b" * 40],
                 ["--is-ancestor", "a" * 40, "b" * 40, "--all"],
                 ["--is-ancestor", "a" * 40], ["--all", "a" * 40, "b" * 40],
                 ["--fork-point", "a" * 40, "b" * 40])
        for options in cases:
            run, recorder, child = self.recorder()
            argv = ["git", "merge-base", *options]
            with self.subTest(options=options), patch("subprocess.Popen") as spawn:
                with self.assertRaisesRegex(WorkflowError, "non-inspection"):
                    recorder.command(child, argv, run)
                spawn.assert_not_called()
                self.assertEqual(recorder._read(child)["commands"], [{
                    "argv_sha256": digest(argv), "cwd": str(run), "status": "rejected", "result": None}])
        run, recorder, child = self.recorder()
        write(recorder.authority.root / "intent.json", {"schema": "workflow/author-closure-inspection-v1"})
        with self.assertRaisesRegex(WorkflowError, "non-inspection"):
            recorder.command(child, ["git", "config", "--get", "arbitrary.key"], run)
        self.assertEqual(recorder._read(child)["commands"][0]["status"], "rejected")

    def test_rejected_closed_child_is_quiescence_only_never_success(self):
        run, recorder, child = self.recorder()
        with self.assertRaises(WorkflowError):
            recorder.command(child, ["git", "merge-base", "--all", "a" * 40, "b" * 40], run)
        with self.assertRaises(WorkflowError):
            owner._guard_preflights(run)
        recorder.closed(child)
        frozen = recorder._read(child)
        owner._guard_preflights(run)
        self.assertEqual(len(owner._children(run, recorder.authority.operation_id, quiescence_only=True)), 1)
        for action in (recorder.verify, lambda: owner._children(run, recorder.authority.operation_id),
                       lambda: owner._finish_inspection(recorder)):
            with self.assertRaises(WorkflowError):
                action()
        self.assertFalse((recorder.authority.root / "outcome.json").exists())
        self.assertEqual(recorder._read(child), frozen)

    def test_rejected_quiescence_still_requires_exact_birth_membership_and_shape(self):
        run, recorder, child = self.recorder()
        with self.assertRaises(WorkflowError):
            recorder.command(child, ["git", "merge-base", "HEAD", "main"], run)
        recorder.closed(child)
        saved = recorder._read(child)
        command = saved["commands"][0]
        for changed in ({**saved, "status": "running"}, {**saved, "identity": None},
                        {**saved, "identity": {"pid": 0, "boot_id": "x", "start_identity": "x"}},
                        {**saved, "sequence": 2}, {**saved, "operation_id": "e" * 64},
                        {**saved, "commands": [{**command, "result": {"exit_code": 0}}]},
                        {**saved, "commands": [{**command, "status": "observed"}]},
                        {**saved, "commands": [{**command, "argv_sha256": "bad"}]},
                        {**saved, "commands": [{**command, "cwd": "relative"}]},
                        {**saved, "commands": [{**command, "raw_argv": ["untrusted"]}]}):
            with self.subTest(changed=changed):
                recorder._write(child, changed)
                with self.assertRaises(WorkflowError):
                    owner._guard_preflights(run)
        recorder._write(child, saved)
        owner._guard_preflights(run)
        write(recorder.authority.root / "children" / ("f" * 64 + ".json"), saved)
        with self.assertRaises(WorkflowError):
            owner._guard_preflights(run)


class AuthorCLITests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "actual macOS child custody qualification")
    def test_executable_entry_admits_the_canonical_data_subject(self):
        from test_workflow_tdd_authoring import InitialTDDAuthoringTests
        fixture, checkout, _ = InitialTDDAuthoringTests.fixture(self, domain="runtime:test-a", active_peer=False)
        run, execution = fixture.run_dir, "FEAT-002"
        # Both creation and consumption of peer assignments enter the pinned
        # runtime. Direct source fixture assignments have different provenance.
        transition = Path(owner.__file__).with_name("workflow_transition.py")
        peer = subprocess.run([sys.executable, "-B", str(transition), "wave-prepare",
                               "--run-dir", str(run), "--execution", "FEAT-001", "--wave", "WAVE-001"],
                              cwd=run, capture_output=True, check=False)
        self.assertEqual(peer.returncode, 0, (peer.stdout.decode(), peer.stderr.decode()))
        (checkout / "tests").mkdir()
        name = "tests/test_initial.py"
        data = b"def test_contract():\n    assert True\n"
        batch = {"schema": "workflow/initial-tdd-author-batch-v1", "action": "apply", "nonce": "c" * 32,
                 "paths": [name], "changes": {name: {"base64": base64.b64encode(data).decode(),
                     "sha256": hashlib.sha256(data).hexdigest(), "mode": 0o600}}}
        path = run / "context/author-cli-batch.json"
        write(path, batch)
        source = Path(owner.__file__).resolve()
        argv = [str(Path(sys.executable).resolve()), "-B", str(source), "run", "--run-dir", str(run),
                "--execution", execution, "--batch", str(path), "--batch-sha256", digest(batch)]
        # Real executable entry, full authorization, subject/claim checks, Git,
        # original OS child custody and data body. Only fixture coordinator and
        # capacity facts are synthetic; no native worker or close is claimed.
        foreign = subprocess.run(argv, cwd=run, capture_output=True, check=False,
                                 env={**os.environ, "CODEX_THREAD_ID": "foreign-cli-fixture"})
        self.assertEqual(foreign.returncode, 1, foreign.stderr.decode())
        self.assertEqual(json.loads(foreign.stdout)["code"], "OWNERSHIP_INVALID")
        self.assertFalse((checkout / name).exists())
        self.assertIsNone(owner.selection(run))
        completed = subprocess.run(argv, cwd=run, capture_output=True, check=False)
        self.assertEqual(completed.returncode, 0, (completed.stdout.decode(), completed.stderr.decode()))
        result = json.loads(completed.stdout)
        self.assertEqual(result["status"], "body_finished")
        self.assertEqual((checkout / name).read_bytes(), data)
        intent, state = owner.selection(run)
        self.assertEqual(state["status"], "body_finished")
        from workflow_runtime import binding
        pinned = Path(binding(run)["catalog"]) / "worktree/scripts/workflow_author_operations.py"
        self.assertEqual(intent["invocation"]["argv"], [*argv[:2], str(pinned), *argv[3:]])
        self.assertEqual(intent["invocation"]["source_sha256"], hashlib.sha256(pinned.read_bytes()).hexdigest())
        self.assertTrue(owner._children(run, result["operation_id"]))
        self.assertFalse((owner._root(run) / result["operation_id"] / "closed.json").exists())


class AuthorLifecycleTests(unittest.TestCase):
    def setUp(self):
        from test_workflow_fixture import fake_author_native
        fake_author_native(self)

    def test_corrected_delivered_wave_history_uses_real_ancestry_recorder(self):
        from test_workflow_execution import GitLifecycleTests
        from workflow_objectives import _authorize_preflight_custody
        import workflow_process
        fixture = GitLifecycleTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.addCleanup(fixture.doCleanups)
        # Existing real owner route: failed integrated wave, corrective task,
        # original validation, seal and promotion. Native worker identities are
        # explicitly synthetic in that reused fixture, not live qualification.
        fixture.test_integrated_failed_wave_correction_preserves_failure_and_blocks_bypass()
        run, execution = fixture.run_dir, "FEAT-001"
        coordinator = read(engine.coordinator_path(run, execution))
        failed_path = engine.wave_path(run, execution, "WAVE-002")
        failed = read(failed_path)
        correcting = read(engine.wave_path(run, execution, "WAVE-003"))
        preserved = {path: path.read_bytes() for path in (
            failed_path, engine.wave_path(run, execution, "WAVE-003"), engine.coordinator_path(run, execution))}
        authority = _authorize_preflight_custody(run, "deterministic-coordinator", "b" * 64)
        with owner._preflight(authority, {"schema": "workflow/author-closure-inspection-v1"}) as recorder:
            with patch.object(recorder, "command", wraps=recorder.command) as commands:
                self.assertTrue(engine._wave_satisfied(run, execution, coordinator, "WAVE-002"))
            owner._finish_inspection(recorder)
        expected = ["git", "-C", coordinator["project_root"], "merge-base", "--is-ancestor",
                    failed["integration_head"], correcting["integration_head"]]
        self.assertIn(expected, [call.args[1] for call in commands.call_args_list])
        self.assertTrue(recorder.verify())
        self.assertTrue(all(path.read_bytes() == data for path, data in preserved.items()))
        # A denied command still creates/cleans its original group anchor, but
        # never launches Git and cannot produce successful inspection evidence.
        rejected = _authorize_preflight_custody(run, "deterministic-coordinator", "c" * 64)
        with owner._preflight(rejected, {"schema": "workflow/author-closure-inspection-v1"}) as denied:
            original_spawn = workflow_process.subprocess.Popen
            with patch.object(workflow_process.subprocess, "Popen", wraps=original_spawn) as spawn:
                with self.assertRaisesRegex(WorkflowError, "non-inspection"):
                    workflow_process._git_completed(["git", "merge-base", "--all", "a" * 40, "b" * 40],
                        cwd=Path(coordinator["project_root"]), timeout=30)
            self.assertFalse(any(call.args[0][0] == "git" for call in spawn.call_args_list))
        owner._guard_preflights(run)
        self.assertTrue(owner._children(run, rejected.operation_id, quiescence_only=True))
        with self.assertRaises(WorkflowError):
            denied.verify()

    def test_real_preflight_data_pending_and_exact_terminal_close(self):
        from test_workflow_tdd_authoring import InitialTDDAuthoringTests
        fixture, checkout, _ = InitialTDDAuthoringTests.fixture(self, domain="runtime:test-a")
        run, execution = fixture.run_dir, "FEAT-002"
        import workflow_tdd_authoring
        with self.assertRaisesRegex(WorkflowError, "conflicts"):
            workflow_tdd_authoring.observe(run, execution, session=fixture.session)
        (checkout / "tests").mkdir()
        name = "tests/test_initial.py"
        data = b"def test_contract():\n    assert True\n"
        batch = {"schema": "workflow/initial-tdd-author-batch-v1", "action": "apply", "nonce": "b" * 32,
                 "paths": [name], "changes": {name: {"base64": base64.b64encode(data).decode(),
                     "sha256": hashlib.sha256(data).hexdigest(), "mode": 0o600}}}
        path = run / "context/author-batch.json"
        write(path, batch)
        with invocation(run, execution, path, digest(batch)):
            with owner.begin(run, execution, path, digest(batch), session=fixture.session) as operation:
                result = owner.apply_batch(operation)
        self.assertEqual((checkout / name).read_bytes(), data)
        self.assertEqual(result["status"], "body_finished")
        # The existing peer's current path claims are disjoint even though a
        # future author task uses the same runtime domain. No domain is edited.
        with engine._execution_transition_lock(run, "FEAT-001"):
            owner.guard_mutation(run, "admission", ("FEAT-001", "WAVE-001", "TASK-001"))
        original_batch = path.read_bytes()
        write(path, {**batch, "action": "capture", "changes": {}})
        with self.assertRaises(WorkflowError):
            owner.guard_mutation(run, "admission", ("FEAT-001", "WAVE-001", "TASK-001"))
        path.write_bytes(original_batch)
        task_path = engine.task_path(run, "FEAT-001", "WAVE-001", "TASK-001")
        task = read(task_path)
        for claims, complete, domains in [([{"kind": "prefix", "path": "tests"}], True, []),
                                           (task["task"]["write_claims"], False, []),
                                           (task["task"]["write_claims"], True, ["migration:shared"])]:
            changed = {**task, "task": {**task["task"], "write_claims": claims,
                                         "ownership_complete": complete, "conflict_domains": domains}}
            write(task_path, changed)
            with self.assertRaises(WorkflowError):
                owner.guard_mutation(run, "admission", ("FEAT-001", "WAVE-001", "TASK-001"))
        write(task_path, task)
        peer_path = engine.coordinator_path(run, "FEAT-001")
        peer = read(peer_path)
        write(peer_path, {**peer, "integration_worktree": str(checkout)})
        with self.assertRaises(WorkflowError):
            owner.guard_mutation(run, "admission", ("FEAT-001", "WAVE-001", "TASK-001"))
        write(peer_path, peer)
        assignment = read(engine.assignment_path(run, "FEAT-001", "WAVE-001", "TASK-001"))
        beat = engine.heartbeat_task(run, "FEAT-001", "WAVE-001", "TASK-001",
            assignment["assignment_digest"], engine.WORKER_PHASES[0], "receipt-native-stub-TASK-001",
            Path(assignment["scope_cwd"]))
        self.assertEqual(beat["status"], "ACTIVE")
        children = owner._children(run, operation.identity)
        self.assertGreater(len(children), 0)
        for row in children:
            child = read(run / "author-operations/preflight" / operation.identity / "children" / row["path"])
            self.assertEqual(child["status"], "quiescent")
            self.assertTrue(child["identity"]["start_identity"])
        # The data was authorized before terminal lookup. Missing original
        # terminal proof cannot close it, and no second body is permitted.
        with self.assertRaises(WorkflowError):
            owner.close(run, operation.identity, {}, session=fixture.session)
        self.assertEqual(owner.selection(run)[1]["status"], "body_finished")
        with invocation(run, execution, path, digest(batch)), self.assertRaises(WorkflowError):
            with owner.begin(run, execution, path, digest(batch), session=fixture.session):
                self.fail("body replay was admitted")
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            engine.seal_tdd_base(run, execution, "test: must remain pending")
        native = {"schema": "fixture/native-terminal", "exit_code": 0,
                  "result_sha256": digest(result), "invocation_sha256": digest(operation.intent["invocation"])}
        with patch("workflow_author_native.verify_exec_terminal", return_value=native):
            original_write = owner.write
            def crash_after_receipt(destination, value, **kwargs):
                if destination == owner._root(run) / operation.identity / "state.json" and value.get("status") == "closed":
                    raise RuntimeError("fixture cut after immutable close receipt")
                return original_write(destination, value, **kwargs)
            with patch.object(owner, "write", side_effect=crash_after_receipt), self.assertRaisesRegex(RuntimeError, "fixture cut"):
                owner.close(run, operation.identity, {"fixture": "independently-tested-reader"}, session=fixture.session)
            retained = (owner._root(run) / operation.identity / "closed.json").read_bytes()
            self.assertEqual(owner.selection(run)[1]["status"], "body_finished")
            receipt = owner.close(run, operation.identity, {"fixture": "independently-tested-reader"}, session=fixture.session)
            self.assertEqual((owner._root(run) / operation.identity / "closed.json").read_bytes(), retained)
            self.assertEqual(receipt["body_outcome"], "applied")
            self.assertEqual(owner.verify_closed(run, execution, operation.identity), receipt)
            self.assertEqual(owner.close(run, operation.identity, {"fixture": "independently-tested-reader"},
                                         session=fixture.session), receipt)
        self.assertEqual((checkout / name).read_bytes(), data)
        self.assertEqual(owner.selection(run)[1]["status"], "closed")


if __name__ == "__main__":
    unittest.main()
