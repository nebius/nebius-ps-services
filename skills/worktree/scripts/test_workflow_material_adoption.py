"""Isolated custody/predicate fixtures; native authority adapters are synthetic."""
from copy import deepcopy
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import workflow_material_adoption as owner
from workflow_state import WorkflowError, digest, read, try_lock, write


class Adapter:
    def custody_check(self, run, intent, state):
        pass

    def command_allowed(self, run, intent, state, argv, cwd):
        # Explicit synthetic authority seam; production only calls frozen owners.
        return [0]

    def revalidate(self, run, intent, state):
        pass

    def process_identity(self, pid):
        # Fixture seam, not native crash-recovery qualification.
        return {"pid": pid, "boot_id": "fixture", "start_identity": "fixture-owned-anchor"}


def pristine():
    fields = ("assignment_digest result_digest commit worker_session_hash dispatched_at "
              "worker_started_at last_heartbeat_at dispatched_clock worker_started_clock "
              "last_heartbeat_clock heartbeat_phase finish_intent").split()
    task = {key: None for key in fields}
    task.update(schema="workflow/task-v1", wave_id="WAVE-001", status="planned",
                task={}, task_definition_digest="a" * 64, attempt=0, heartbeat_sequence=0,
                worker_session_hash_history=[])
    wave = dict(status="planned", task_ids=["TASK-001"], ready_task_ids=["TASK-001"],
                active_task_ids=[], admitted_task_ids=[], integrated_task_ids=[],
                cleanup_retained=[], base_head=None, integration_head=None)
    inventory = {key: [] for key in ("assignments selected_assignments results admissions "
                 "native_launches sessions worker_paths worker_branches worker_registrations "
                 "allocation_journals worker_slots diagnostic_slots evaluators runtime_leases "
                 "recovery_history revision_history").split()}
    return {"status": "prepared", "active_wave": None}, {"WAVE-001": wave}, {"TASK-001": task}, inventory


class MaterialAdoptionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.run = Path(temporary.name).resolve() / "run-test"
        self.intent = {"schema": owner.SCHEMA, "run_dir": str(self.run), "cohort": "fixture-only"}
        self.operation = owner._Operation(self.run, self.intent, Adapter())
        # This predicate/custody fixture has no Git workspace. The integration
        # fixture exercises the real registered workspace authorization.
        guard = mock.patch("workflow_workspace.guard_paths")
        guard.start()
        self.addCleanup(guard.stop)

    def test_invalid_proposal_has_no_effect(self):
        with self.assertRaisesRegex(WorkflowError, "artifact reference"):
            with owner.open_adoption(self.run, "SLICE-008", {}, session="fixture"):
                self.fail("invalid entry admitted")
        self.assertFalse(self.run.exists())

    def test_full_pristine_projection_and_each_history_inventory(self):
        coordinator, waves, tasks, inventory = pristine()
        before = deepcopy((coordinator, waves, tasks, inventory))
        owner.pristine_records(coordinator, waves, tasks, deepcopy(waves), deepcopy(tasks), inventory)
        for key in inventory:
            with self.subTest(key=key):
                bad = {**inventory, key: ["orphan"]}
                with self.assertRaises(WorkflowError):
                    owner.pristine_records(coordinator, waves, tasks, waves, tasks, bad)
        with self.assertRaises(WorkflowError):
            owner.pristine_records(coordinator, waves, tasks, waves, tasks, {})
        self.assertEqual(before, (coordinator, waves, tasks, inventory))

    def test_task_history_cannot_be_normalized_by_expected_projection(self):
        coordinator, waves, tasks, inventory = pristine()
        for field, value in [("attempt", 1), ("attempt", False), ("heartbeat_sequence", 1),
                             ("worker_session_hash_history", ["native"]),
                             ("dispatched_clock", {"clock": 1}), ("unknown", None)]:
            with self.subTest(field=field):
                bad = deepcopy(tasks)
                bad["TASK-001"][field] = value
                with self.assertRaises(WorkflowError):
                    owner.pristine_records(coordinator, waves, bad, waves, bad, inventory)

    def test_pending_blocks_every_participant_and_same_id_is_not_capability(self):
        self.operation.begin()
        for action in owner.PARTICIPANTS:
            with self.subTest(action=action), self.assertRaises(WorkflowError):
                owner.guard_participant(self.run, action)
        other = owner._Operation(self.run, {**self.intent, "cohort": "different"}, Adapter())
        with self.assertRaises(WorkflowError):
            other.begin()

    def test_exact_stage_capability_and_append_only_history(self):
        self.operation.begin()
        def publish(operation):
            owner.guard_participant(self.run, "pair")
            with self.assertRaises(WorkflowError):
                owner.guard_participant(self.run, "objective")
            return {"published": "fixture"}
        self.operation.stage("admitted", publish)
        self.assertEqual(owner.selection(self.run)[1]["stage"], "canonical_published")
        first = (self.operation.directory / "stage-0000.json").read_bytes()
        with self.assertRaises(WorkflowError):
            self.operation.stage("admitted", publish)
        self.assertEqual(first, (self.operation.directory / "stage-0000.json").read_bytes())
        with self.assertRaises(WorkflowError):
            owner.guard_participant(self.run, "pair")

    def test_interrupt_and_unknown_child_remain_exclusive_no_replay(self):
        self.operation.begin()
        def partial(operation):
            identity = {"pid": 123, "boot_id": "fixture", "start_identity": "fixture"}
            child_id = digest({"sequence": 0, "number": 1})
            write(operation.directory / f"children/{child_id}.json", {
                "intent_sha256": operation.identity, "stage": "admitted", "sequence": 0,
                "number": 1, "identity": identity, "commands": [], "status": "running"})
            raise RuntimeError("simulated parent interruption")
        with self.assertRaises(RuntimeError):
            self.operation.stage("admitted", partial)
        self.assertEqual(owner.selection(self.run)[1]["status"], "interrupted")
        with self.assertRaises(WorkflowError):
            self.operation.begin()
        with self.assertRaises(WorkflowError):
            owner.guard_participant(self.run, "objective")
        self.assertEqual(len(self.operation.unresolved_children()), 1)

    def test_corrupt_completed_pointer_does_not_release_exclusion(self):
        self.operation.begin()
        state = read(self.operation.directory / "state.json")
        write(self.operation.directory / "state.json", {**state, "status": "complete"})
        with self.assertRaises(WorkflowError):
            owner.guard_participant(self.run, "pair")

    def test_durable_child_record_precedes_launch_and_real_group_is_quiescent(self):
        self.operation.begin()
        marker = self.run / "child-marker"
        runner = owner.__dict__.get("run_owned")
        self.assertIsNone(runner)  # The runner is loaded only inside admitted child work.
        def effect(operation):
            output = operation.child([sys.executable, "-B", "-c",
                                      "from pathlib import Path;import json,sys;"
                                      "p=Path(sys.argv[1]);r=list(p.glob('*.json'));"
                                      "assert len(r)==1 and json.loads(r[0].read_text())['status']=='running';"
                                      "Path(sys.argv[2]).write_text('owned');print('ok')",
                                      str(operation.directory / "children"), str(marker)],
                                     cwd=self.run, env=dict(os.environ))
            self.assertEqual(output, b"ok\n")
            return {"marker": "owned"}
        self.operation.stage("admitted", effect)
        self.assertEqual(marker.read_text(), "owned")
        self.assertEqual(self.operation.unresolved_children(), [])

    def test_failed_child_retains_failure_and_stops_stage(self):
        self.operation.begin()
        with self.assertRaises(WorkflowError):
            self.operation.stage("admitted", lambda op: op.child(
                [sys.executable, "-B", "-c", "raise SystemExit(7)"], cwd=self.run, env=dict(os.environ)))
        child = read(next((self.operation.directory / "children").glob("*.json")))
        self.assertEqual(child["commands"][0]["result"]["exit_code"], 7)
        self.assertEqual(child["status"], "quiescent")
        self.assertEqual(owner.selection(self.run)[1]["status"], "interrupted")

    def test_shared_original_group_closes_after_command_observations(self):
        import worktree_operation
        self.operation.begin()
        def effect(operation):
            with worktree_operation.operation("fixture shared group"):
                for value in ("first", "second"):
                    result = worktree_operation.run([sys.executable, "-B", "-c", f"print({value!r})"],
                                                   cwd=self.run, env=dict(os.environ))
                    self.assertEqual(result.returncode, 0)
                row = operation.children()[0]
                self.assertEqual(row["status"], "running")
                self.assertEqual(len(operation.unresolved_children()), 1)
                self.assertEqual([c["result"]["local_group_quiescent"] for c in row["commands"]], [False, False])
            after = operation.children()[0]
            self.assertEqual(after["identity"], row["identity"])
            self.assertEqual(after["commands"], row["commands"])
            self.assertEqual(after["status"], "quiescent")
            return {"original_group_closed": True}
        self.operation.stage("admitted", effect)
        self.assertEqual(owner.selection(self.run)[1]["stage"], "canonical_published")

    def test_shared_group_missing_close_and_damaged_terminal_proof_deny(self):
        import worktree_operation
        cases = ("missing-close", "foreign-close", "incomplete-stream", "unobserved-command",
                 "invalid-birth", "wrong-membership", "unaccepted-exit")
        for case in cases:
            with self.subTest(case=case):
                run = self.run / case
                operation = owner._Operation(run, {**self.intent, "run_dir": str(run)}, Adapter())
                operation.begin()
                def effect(op):
                    if case == "missing-close":
                        close = mock.patch.object(owner._ChildRecorder, "closed", return_value=None)
                    else:
                        close = mock.patch.object(owner._ChildRecorder, "closed", wraps=None,
                                                  autospec=True, side_effect=original_close)
                    with close:
                        with worktree_operation.operation("fixture original group"):
                            worktree_operation.run([sys.executable, "-B", "-c", "print('terminal')"],
                                                   cwd=run, env=dict(os.environ))
                    path = next((op.directory / "children").glob("*.json"))
                    row = read(path)
                    if case == "foreign-close":
                        recorder = owner._ChildRecorder(op, read(op.directory / "state.json"))
                        recorder.closed("f" * 64)
                    elif case == "incomplete-stream":
                        row["commands"][0]["result"]["streams"]["stdout"]["complete"] = False
                    elif case == "unobserved-command":
                        row["commands"][0].update(status="running", result=None)
                    elif case == "invalid-birth":
                        row["identity"]["pid"] = False
                    elif case == "wrong-membership":
                        row["number"] += 1
                    elif case == "unaccepted-exit":
                        row["commands"][0]["result"]["exit_code"] = 1
                    write(path, row)
                    return {"must_not_publish": True}
                original_close = owner._ChildRecorder.closed
                expected_error = FileNotFoundError if case == "foreign-close" else WorkflowError
                with self.assertRaises(expected_error):
                    operation.stage("admitted", effect)
                self.assertEqual(owner.selection(run)[1]["status"], "interrupted")
                self.assertFalse((operation.directory / "stage-0000.json").exists())

    def test_anchor_intent_precedes_actual_spawn_and_failure_stays_pending(self):
        self.operation.begin()
        import workflow_process
        def denied_spawn(*args, **kwargs):
            rows = self.operation.children()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["status"], "planned")
            self.assertIsNone(rows[0]["identity"])
            raise OSError("synthetic anchor-spawn interruption")
        with mock.patch.object(workflow_process.subprocess, "Popen", side_effect=denied_spawn):
            with self.assertRaisesRegex(OSError, "anchor-spawn"):
                self.operation.stage("admitted", lambda op: op.child(
                    [sys.executable, "-B", "-c", "pass"], cwd=self.run, env=dict(os.environ)))
        self.assertEqual(len(self.operation.unresolved_children()), 1)
        with self.assertRaises(WorkflowError):
            owner.guard_participant(self.run, "pair")

    def test_normal_git_wrapper_attaches_original_material_custody(self):
        self.operation.begin()
        import workflow_process
        def inspect(operation):
            result = workflow_process._git_completed(["git", "--version"], cwd=self.run,
                                                     timeout=10, text=True)
            self.assertEqual(result.returncode, 0)
            self.assertTrue(result.stdout.startswith("git version "))
            return {"inspection": "complete"}
        self.operation.stage("admitted", inspect)
        rows = self.operation.children()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["commands"][0]["argv_sha256"], digest(["git", "-C", str(self.run), "--version"]))
        self.assertTrue(rows[0]["commands"][0]["result"]["local_group_quiescent"])
        self.assertEqual(self.operation.unresolved_children(), [])

    def test_inspection_bridge_rejects_material_write_even_if_recorder_admits_it(self):
        self.operation.begin()
        import workflow_process
        original_spawn = workflow_process.subprocess.Popen
        with mock.patch.object(workflow_process.subprocess, "Popen", wraps=original_spawn) as spawn:
            with self.assertRaisesRegex(workflow_process.ProcessCleanupError, "non-inspection"):
                self.operation.stage("admitted", lambda op: workflow_process._git_completed(
                    ["git", "update-ref", "refs/heads/escape", "a" * 40], cwd=self.run, timeout=10))
        self.assertFalse(any(call.args[0][0] == "git" for call in spawn.call_args_list))
        self.assertEqual(owner.selection(self.run)[1]["status"], "interrupted")

    def test_callback_cannot_swallow_failed_child(self):
        self.operation.begin()
        def swallow(operation):
            try:
                operation.child([sys.executable, "-B", "-c", "raise SystemExit(7)"],
                                cwd=self.run, env=dict(os.environ))
            except WorkflowError:
                pass
            return {"false_success": True}
        with self.assertRaisesRegex(WorkflowError, "failed child cannot be hidden"):
            self.operation.stage("admitted", swallow)
        self.assertEqual(owner.selection(self.run)[1]["status"], "interrupted")

    def test_parent_death_with_live_child_keeps_pending_exclusion(self):
        self.run.mkdir(parents=True)
        marker = self.run / "live-child"
        child = "from pathlib import Path;import os,time,sys;Path(sys.argv[1]).write_text(str(os.getpid()));time.sleep(6)"
        producer = (
            "import os,sys;from pathlib import Path;import workflow_material_adoption as o;"
            "from test_workflow_material_adoption import Adapter;"
            "from unittest.mock import patch;patch('workflow_workspace.guard_paths').start();"
            "r=Path(sys.argv[1]);op=o._Operation(r,{'schema':o.SCHEMA,'run_dir':str(r),'cohort':'fixture-only'},Adapter());"
            "op.begin();op.stage('admitted',lambda x:x.child([sys.executable,'-B','-c',sys.argv[2],sys.argv[3]],cwd=r,env=dict(os.environ)))")
        process = subprocess.Popen([sys.executable, "-B", "-c", producer, str(self.run), child, str(marker)],
                                   cwd=Path(__file__).parent, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        group_id = None
        child_pid = None
        try:
            deadline = time.monotonic() + 3
            while not marker.exists() and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertTrue(marker.exists())
            child_pid = int(marker.read_text())
            row = read(next((self.operation.directory / "children").glob("*.json")))
            group_id = row["identity"]["pid"]
            self.assertEqual(os.getpgid(child_pid), group_id)
            process.kill()
            process.wait(timeout=3)
            os.kill(child_pid, 0)
            self.assertEqual(owner.selection(self.run)[1]["status"], "running")
            with self.assertRaises(WorkflowError):
                owner.guard_participant(self.run, "objective")
            with self.assertRaises(WorkflowError):
                self.operation.begin()
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
            # Only this exact fixture-created child/group is eligible cleanup.
            if child_pid is not None and group_id is not None:
                try:
                    if os.getpgid(child_pid) == group_id:
                        os.killpg(group_id, 9)
                except ProcessLookupError:
                    pass
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    try:
                        os.killpg(group_id, 0)
                    except ProcessLookupError:
                        break
                    time.sleep(.01)
                else:
                    self.fail("fixture child-group cleanup is unproven")

    def test_all_or_none_lock_contention_has_no_body_retry(self):
        root = self.run / "execution/SLICE-008"
        root.mkdir(parents=True)
        script = ("import fcntl,os,sys;f=open(sys.argv[1],'a');os.fchmod(f.fileno(),0o600);"
                  "fcntl.flock(f,fcntl.LOCK_EX);print('held',flush=True);sys.stdin.read()")
        process = subprocess.Popen([sys.executable, "-B", "-c", script, str(root / "transition.lock")],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(process.stdout.readline().strip(), "held")
            with self.assertRaises(WorkflowError), mock.patch("workflow_state.time.sleep", side_effect=AssertionError("wait")):
                with owner._locks(self.run, "SLICE-008", digest(self.intent)):
                    self.fail("contended body ran")
            with try_lock(owner._root(self.run) / digest(self.intent), "custody.lock"):
                pass
        finally:
            process.communicate("")
        with owner._locks(self.run, "SLICE-008", digest(self.intent)):
            with owner._locks(self.run, "SLICE-008", digest(self.intent)):
                pass


if __name__ == "__main__":
    unittest.main()
