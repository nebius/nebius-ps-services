"""Bounded synthetic app probes and real, exactly owned tiny process controls."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from local_workflow import hosts, supervisor as s


def row(pid, parent, executable="/fixture/codex", birth="boot:start"):
    return {"pid": pid, "ppid": parent, "uid": os.getuid(),
            "executable": executable, "start_identity": birth}


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="local-supervisor-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.root.chmod(0o700)
        self.config = {"schema": "local-workflow/project-v1", "host": "codex",
                       "database": str(self.root / "state.sqlite")}
        s._write(self.root / "project.json", self.config)
        self.app = s._identity(row(888, 1), "codex")
        self.self_row = s._probe(os.getpid())
        self.identity = s._identity(self.self_row, "codex")

    def intent(self, *, status="launching", process=None):
        value = {"schema": "local-workflow/supervisor-v1", "invocation": "a" * 32,
                 "status": status, "app_identity": self.app, "process": process,
                 "project_sha256": hashlib.sha256(json.dumps(self.config, sort_keys=True).encode()).hexdigest()}
        s._write(self.root / "supervisor.json", value)
        return value

    def test_discovers_topmost_verified_same_host_ancestor(self):
        chain = {30: row(30, 20, "/bin/python"), 20: row(20, 10), 10: row(10, 1, "/Applications/Codex.app/Contents/MacOS/Codex")}
        with patch.dict(os.environ, {}, clear=True), patch.object(os, "getpid", return_value=30), patch.object(s, "_probe", side_effect=chain.get):
            self.assertEqual(s.discover_app("codex"), s._identity(chain[10], "codex"))

    def test_unknown_generic_wrapper_and_conflicting_hosts_are_rejected(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(os, "getpid", return_value=30):
            for chain in ({30: row(30, 1, "/bin/node")},
                          {30: row(30, 20), 20: row(20, 1, "/fixture/claude")},
                          {30: row(30, 20), 20: row(20, 30)}):
                with self.subTest(chain=chain), patch.object(s, "_probe", side_effect=chain.get):
                    with self.assertRaises(s.SupervisorError):
                        s.discover_app("codex")

    def test_changed_ancestry_is_not_adopted(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(os, "getpid", return_value=30), patch.object(s, "_probe", side_effect=[row(30, 1), row(30, 1, birth="reused")]):
            with self.assertRaisesRegex(s.SupervisorError, "changed"):
                s.discover_app("codex")

    def test_verified_shell_ends_native_chain_before_unrelated_login(self):
        chain = {30: row(30, 20), 20: row(20, 10), 10: row(10, 9, "/bin/zsh")}
        with patch.dict(os.environ, {}, clear=True), patch.object(os, "getpid", return_value=30), patch.object(s, "_probe", side_effect=chain.__getitem__) as probe:
            self.assertEqual(s.discover_app("codex"), s._identity(chain[20], "codex"))
            self.assertNotIn(unittest.mock.call(9), probe.call_args_list)

    def test_claude_python_wrapper_ends_chain_before_outer_codex(self):
        chain = {
            40: row(40, 30, "/fixture/hook-python"),
            30: row(30, 20, "/fixture/claude"),
            20: row(20, 10, "/fixture/python3"),
            10: row(10, 1, "/fixture/codex"),
        }
        with patch.dict(os.environ, {}, clear=True), patch.object(os, "getpid", return_value=40), patch.object(s, "_probe", side_effect=chain.__getitem__) as probe:
            self.assertEqual(s.discover_app("claude"), s._identity(chain[30], "claude"))
            self.assertEqual(probe.call_args_list, [unittest.mock.call(pid) for pid in (40, 30, 20, 40, 30, 20)])

    def test_non_native_boundary_is_rechecked_for_identity_and_parent_changes(self):
        original = row(20, 10, "/fixture/python3")
        for change in ({"uid": os.getuid() + 1}, {"start_identity": "reused"},
                       {"executable": "/replaced/python3"}, {"ppid": 9}):
            chain = {40: row(40, 30, "/fixture/hook-python"),
                     30: row(30, 20, "/fixture/claude"), 20: original}
            calls = []

            def probe(pid):
                calls.append(pid)
                return {**original, **change} if pid == 20 and calls.count(pid) == 2 else chain[pid]

            with self.subTest(change=change), patch.dict(os.environ, {}, clear=True), patch.object(os, "getpid", return_value=40), patch.object(s, "_probe", side_effect=probe):
                with self.assertRaisesRegex(s.SupervisorError, "ancestry changed"):
                    s.discover_app("claude")
            self.assertNotIn(10, calls)

    def test_foreign_native_uid_and_contiguous_other_host_remain_refused(self):
        for parent in ({**row(30, 1, "/fixture/claude"), "uid": os.getuid() + 1},
                       row(30, 1, "/fixture/codex")):
            chain = {40: row(40, 30, "/fixture/claude"), 30: parent}
            with self.subTest(parent=parent), patch.dict(os.environ, {}, clear=True), patch.object(os, "getpid", return_value=40), patch.object(s, "_probe", side_effect=chain.__getitem__):
                with self.assertRaisesRegex(s.SupervisorError, "conflicting hosts"):
                    s.discover_app("claude")

    def test_native_children_cannot_attach_even_with_host_environment(self):
        for host in ("codex", "claude"):
            with patch.dict(os.environ, {"CODEX_THREAD_ID": "parent"}, clear=True):
                environment = hosts._native_environment(host)
            self.assertEqual(environment["LOCAL_WORKFLOW_CHILD"], "1")
            self.assertNotIn("CODEX_THREAD_ID", environment)
            with patch.dict(os.environ, environment, clear=True), patch.object(s, "_probe") as probe:
                with self.assertRaisesRegex(s.SupervisorError, "children"):
                    s.discover_app(host)
                probe.assert_not_called()

    def test_pid_reuse_and_executable_replacement_do_not_match(self):
        for replacement in (None, row(888, 1, birth="later"), row(888, 1, "/different/codex"),
                            {**row(888, 1), "uid": os.getuid() + 1}):
            with self.subTest(replacement=replacement), patch.object(s, "_probe", return_value=replacement):
                self.assertFalse(s.alive(self.app))
        with patch.object(s, "_probe", side_effect=s.SupervisorError("unreadable")):
            with self.assertRaises(s.SupervisorError):
                s.alive(self.app)

    def test_real_owned_tiny_child_has_exact_birth_then_exits(self):
        child = subprocess.Popen([sys.executable, "-I", "-B", "-c", "import os,time; os.write(1,b'R'); time.sleep(5)"],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            self.assertEqual(child.stdout.read(1), b"R")
            identity = s._identity(s._probe(child.pid), "codex")
            self.assertTrue(s.alive(identity))
            child.terminate()  # This test owns this exact still-unreaped child.
            child.wait(timeout=2)
            self.assertFalse(s.alive(identity))
        finally:
            child.stdout.close()
            if child.poll() is None:
                child.kill()
                child.wait(timeout=2)

    def test_stopped_project_states_never_launch(self):
        with patch.object(s, "discover_app", return_value=self.app), patch.object(s.subprocess, "Popen") as launch:
            for state in ("paused", "cancelled", "completed"):
                with patch.object(s, "_admission", return_value=(self.config, state)):
                    self.assertEqual(s.ensure(self.root, "codex"), {"status": "not_started", "project_state": state})
            launch.assert_not_called()

    def test_live_supervisor_is_reused_without_release_verification(self):
        self.intent(status="running", process=self.identity)
        with patch.object(s, "discover_app", return_value=self.app), patch.object(s, "_admission", return_value=(self.config, "active")), patch.object(s, "_pinned_script") as pinned, patch.object(s.subprocess, "Popen") as launch:
            result = s.ensure(self.root, "codex")
            self.assertEqual(result["status"], "running")
            self.assertTrue(result["existing"])
            pinned.assert_not_called()
            launch.assert_not_called()

    def test_unknown_launch_is_not_replayed(self):
        self.intent()
        with patch.object(s, "discover_app", return_value=self.app), patch.object(s, "_admission", return_value=(self.config, "active")), patch.object(s.subprocess, "Popen") as launch:
            self.assertEqual(s.ensure(self.root, "codex")["status"], "unknown")
            launch.assert_not_called()

    def test_launch_race_publishes_once_and_uses_pinned_entry(self):
        barrier = threading.Barrier(8)
        calls = []
        pinned = self.root / "runtime/worktree/scripts/local_workflow/supervisor.py"
        def launch(argv, **options):
            intent = s._read(self.root / "supervisor.json")
            self.assertEqual(intent["status"], "launching")
            self.assertEqual(argv[2], str(pinned))
            self.assertTrue(options["start_new_session"])
            self.assertEqual(options["env"]["LOCAL_WORKFLOW_CHILD"], "1")
            self.assertEqual(os.fstat(options["stdout"]).st_mode & 0o777, 0o600)
            calls.append(argv)
            time.sleep(0.03)
            s._write(self.root / "supervisor.json", {**intent, "status": "running", "process": self.identity})
            return type("FakeChild", (), {"pid": os.getpid(), "poll": lambda _self: None})()
        def invoke(_):
            barrier.wait(timeout=2)
            return s.ensure(self.root, "codex")
        with patch.object(s, "discover_app", return_value=self.app), patch.object(s, "_admission", return_value=(self.config, "active")), patch.object(s, "_pinned_script", return_value=pinned), patch.object(s.subprocess, "Popen", side_effect=launch):
            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(invoke, range(8)))
            self.assertEqual(len(calls), 1)
            self.assertTrue(any(result["status"] == "running" for result in results))
            self.assertTrue(s.ensure(self.root, "codex")["existing"])

    def test_foreign_app_identity_cannot_attach(self):
        with patch.object(s, "discover_app", return_value=self.app), patch.object(s, "_admission", return_value=(self.config, "active")), patch.object(s.subprocess, "Popen") as launch:
            result = s.ensure(self.root, "codex", {**self.app, "pid": 889})
            self.assertEqual(result["status"], "blocked")
            launch.assert_not_called()

    def test_cross_host_returns_existing_owner_without_discovery_or_new_budget(self):
        self.intent(status="running", process=self.identity)
        with patch.object(s, "discover_app") as discover, patch.object(s, "_admission") as admission, patch.object(s.subprocess, "Popen") as launch:
            result = s.ensure(self.root, "claude")
            self.assertEqual(result["process"]["host"], "codex")
            self.assertTrue(result["existing"])
            discover.assert_not_called()
            admission.assert_not_called()
            launch.assert_not_called()
        (self.root / "supervisor.json").unlink()
        with patch.object(s, "discover_app") as discover, patch.object(s.subprocess, "Popen") as launch:
            self.assertEqual(s.ensure(self.root, "claude"), {"status": "not_started", "reason": "owning_host_required"})
            discover.assert_not_called()
            launch.assert_not_called()

    def test_private_state_rejects_symlinks_hardlinks_and_exposed_modes(self):
        path = self.root / "record.json"
        s._write(path, {"fixture": True})
        alias = self.root / "alias.json"
        alias.symlink_to(path)
        with self.assertRaises(s.SupervisorError):
            s._read(alias)
        alias.unlink()
        os.link(path, alias)
        with self.assertRaises(s.SupervisorError):
            s._read(path)
        alias.unlink()
        path.chmod(0o644)
        with self.assertRaises(s.SupervisorError):
            s._read(path)

    def test_admission_reads_existing_store_and_rejects_different_config(self):
        from local_workflow.project_store import ProjectStore
        config = {**self.config, "project_id": "a" * 64, "project_root": str(self.root),
                  "profile": "implement", "objective": "Fixture", "max_workers": 1}
        s._write(self.root / "project.json", config)
        store = ProjectStore(config["database"])
        store.admit(config, [{"id": "one", "goal": "Fixture", "dependencies": [], "write_paths": ["x"]}])
        before = store.project()
        self.assertEqual(s._admission(self.root, "codex"), (config, "active"))
        self.assertEqual(store.project(), before)
        s._write(self.root / "project.json", {**config, "objective": "Changed"})
        with self.assertRaisesRegex(s.SupervisorError, "differs"):
            s._admission(self.root, "codex")

    def test_real_supervisor_handshake_then_app_exit_with_fixture_project(self):
        # Explicit fixture seams: a tiny fake Project and memory sampler; real
        # supervisor source, private launch, native PID birth probes and exit.
        package = self.root / "fixture-runtime/worktree/scripts/local_workflow"
        package.mkdir(parents=True, mode=0o700)
        (package / "__init__.py").write_text("")
        entry = package / "supervisor.py"
        entry.write_bytes(Path(s.__file__).read_bytes())
        (package / "watcher.py").write_text(
            "def run(directory,callback):\n"
            " from .project import Project\n"
            " return Project(directory).execute(callback)\n")
        (package / "hosts.py").write_text(
            "import json\n_strict_json=json.loads\ndef _memory_sample(): return {'status':'normal'}\n")
        (package / "project_store.py").write_text(
            "import json\nfrom pathlib import Path\n"
            "class ProjectStore:\n"
            " def __init__(self,path,create=False): self.path=Path(path)\n"
            " def project(self): return {'config':json.loads((self.path.parent/'project.json').read_text()),'state':'active'}\n")
        (package / "project.py").write_text(
            "import time\nclass Project:\n"
            " def __init__(self,directory): pass\n"
            " def execute(self,stop_requested):\n"
            "  while not stop_requested(): time.sleep(0.01)\n"
            "  return {'status':'interrupted'}\n")
        database = Path(self.config["database"])
        database.touch(mode=0o600)
        app = subprocess.Popen([sys.executable, "-I", "-B", "-c", "import os,time; os.write(1,b'R'); time.sleep(5)"],
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        children, launch = [], subprocess.Popen
        def spawn(*args, **options):
            child = launch(*args, **options)
            children.append(child)
            return child
        try:
            self.assertEqual(app.stdout.read(1), b"R")
            app_identity = s._identity(s._probe(app.pid), "codex")
            with patch.object(s, "discover_app", return_value=app_identity), patch.object(s, "_admission", return_value=(self.config, "active")), patch.object(s, "_pinned_script", return_value=entry), patch.object(s.subprocess, "Popen", side_effect=spawn):
                result = s.ensure(self.root, "codex")
            logs = [path.read_text() for path in (self.root / "supervisors").glob("*/supervisor.log")]
            self.assertEqual(result["status"], "running", logs)
            self.assertEqual(len(children), 1)
            self.assertEqual(result["process"]["pid"], children[0].pid)
            self.assertTrue(s.alive(result["process"]))
            app.terminate()
            app.wait(timeout=2)
            self.assertEqual(children[0].wait(timeout=2), 0)
            self.assertFalse(s.alive(result["process"]))
            self.assertEqual(s._read(self.root / "supervisor.json")["status"], "stopped")
        finally:
            app.stdout.close()
            for child in [*children, app]:
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait(timeout=2)

    def test_serve_app_exit_requests_project_cleanup_without_app_signal(self):
        self.intent()
        def execute(_project, callback):
            self.assertFalse(callback())
            with patch.object(s, "alive", return_value=False):
                self.assertTrue(callback())
            return {"status": "interrupted"}
        with patch.object(s, "_admission", return_value=(self.config, "active")), patch.object(s, "alive", return_value=True), patch.object(s, "_execute", side_effect=execute), patch.object(hosts, "_memory_sample", return_value={"status": "normal"}), patch.object(os, "kill") as kill:
            self.assertEqual(s.serve(self.root, self.app)["status"], "interrupted")
            self.assertEqual(s._read(self.root / "supervisor.json")["status"], "stopped")
            kill.assert_not_called()

    def test_serve_signal_and_unknown_memory_are_cooperative_stop(self):
        for status in ("normal", "unknown", "critical", "warning"):
            self.intent()
            def execute(_project, callback):
                self.assertEqual(callback(), status in {"unknown", "critical"})
                signal.raise_signal(signal.SIGTERM)
                self.assertTrue(callback())
                return {"status": "interrupted"}
            previous = signal.getsignal(signal.SIGTERM)
            with patch.object(s, "_admission", return_value=(self.config, "active")), patch.object(s, "alive", return_value=True), patch.object(s, "_execute", side_effect=execute), patch.object(hosts, "_memory_sample", return_value={"status": status}):
                s.serve(self.root, self.app)
            self.assertEqual(signal.getsignal(signal.SIGTERM), previous)

    def test_cancelling_project_reaches_only_existing_project_cleanup_owner(self):
        self.intent()
        with patch.object(s, "_admission", return_value=(self.config, "cancelling")), patch.object(s, "alive", return_value=True), patch.object(s, "_execute", return_value={"status": "cancelled"}) as execute:
            self.assertEqual(s.serve(self.root, self.app), {"status": "cancelled"})
            execute.assert_called_once()

    def test_old_child_cannot_consume_successor_launch(self):
        self.intent()
        with patch.object(s, "_execute") as execute:
            with self.assertRaisesRegex(s.SupervisorError, "authority changed"):
                s.serve(self.root, self.app, invocation="b" * 32)
            execute.assert_not_called()

    def test_execute_lock_is_exclusive_and_exception_still_closes_handshake(self):
        self.intent()
        with s._lock(self.root / "supervisor.lock"):
            with self.assertRaisesRegex(s.SupervisorError, "already active"):
                s.serve(self.root, self.app)
        with patch.object(s, "_admission", return_value=(self.config, "active")), patch.object(s, "alive", return_value=True), patch.object(s, "_execute", side_effect=RuntimeError("private fixture content")):
            with self.assertRaises(RuntimeError):
                s.serve(self.root, self.app)
        text = (self.root / "supervisor.json").read_text()
        self.assertNotIn("private fixture content", text)
        self.assertEqual(json.loads(text)["status"], "stopped")


if __name__ == "__main__":
    unittest.main()
