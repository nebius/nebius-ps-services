"""Core CLI process/error identity after runtime selection, with disposable state.

Pinned runtime dispatch has independent subprocess coverage in
test_workflow_runtime.py; this suite preserves the real CLI main and helper calls.
"""
from pathlib import Path
import fcntl
import json
import os
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parent
CLI = SCRIPTS / "repair_control.py"


class RepairCLIIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.project = self.root / "project"
        self.run = self.project / "run"
        self.project.mkdir(mode=0o700)
        self.run.mkdir(mode=0o700)
        self.startup = self.root / "startup"
        self.startup.mkdir(mode=0o700)
        (self.startup / "sitecustomize.py").write_text(
            "import workflow_runtime\n"
            "workflow_runtime.dispatch = lambda entrypoint: None\n")
        self.env = {"PATH": os.environ.get("PATH", ""), "CODEX_THREAD_ID": "fixture-cli-identity",
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "PYTHONPATH": os.pathsep.join((str(self.startup), str(SCRIPTS),
                        str(SCRIPTS.parents[1] / "worktree/scripts")))}

    def cli(self, *, env=None):
        return subprocess.run([sys.executable, "-B", str(CLI), "complete-prerequisite-work",
            "--run-dir", str(self.run), "--execution", "FEAT-001", "--receipt-sha256", "a" * 64],
            cwd=self.root, env=env or self.env, capture_output=True, text=True, check=False)

    def inventory(self):
        return {str(path.relative_to(self.project)): (path.stat().st_mode & 0o777,
                path.read_bytes() if path.is_file() else None) for path in self.project.rglob("*")}

    def test_actual_cli_lock_error_is_json_exit_two_without_effects(self):
        lock = self.project / "transition.lock"
        lock.touch(mode=0o600)
        sentinel = self.run / "retained-repair.json"
        sentinel.write_text('{"history":"preserved","attempts":3}\n')
        sentinel.chmod(0o600)
        before = self.inventory()
        with lock.open("r+") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            result = self.cli()
        self.assertEqual(self.inventory(), before)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stderr, "")
        value = json.loads(result.stdout)
        self.assertEqual(set(value), {"error", "message"})
        self.assertEqual(value["error"], "WORKFLOW_BUSY")
        self.assertIn("another transition is active", value["message"])
        self.assertNotIn("Traceback", result.stdout)

    def test_normal_import_and_helper_share_one_error_identity(self):
        code = """
import json, sys
import repair_control
import repair_prerequisite_work
assert repair_prerequisite_work._owner() is repair_control
assert sys.modules['__main__'] is not repair_control
try:
    repair_prerequisite_work._require(False, 'fixture typed rejection')
except repair_control.RepairControlError as error:
    print(json.dumps({'error': error.code}))
else:
    raise AssertionError('typed rejection was lost')
"""
        result = subprocess.run([sys.executable, "-B", "-c", code], cwd=self.root,
            env={**self.env, "PYTHONPATH": str(SCRIPTS)}, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"error": "PREREQUISITE_WORK_INVALID"})
        self.assertEqual(result.stderr, "")

    def test_actual_cli_does_not_swallow_unexpected_helper_errors(self):
        # Test-only fault injection before entry; the real CLI/main still runs.
        startup = self.startup / "sitecustomize.py"
        startup.write_text(startup.read_text() +
            "import repair_prerequisite_work\n"
            "def unexpected(*args, **kwargs):\n"
            "    raise RuntimeError('fixture unexpected helper failure')\n"
            "repair_prerequisite_work.complete = unexpected\n")
        before = self.inventory()
        result = self.cli()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("RuntimeError: fixture unexpected helper failure", result.stderr)
        self.assertEqual(self.inventory(), before)


if __name__ == "__main__":
    unittest.main()
