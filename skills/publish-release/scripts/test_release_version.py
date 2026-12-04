from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import release_version as rv
from release_checkpoint import ReleaseError
from test_publish_release_doer import GitFixture


def make_adapter(project: Path, script: str | None = None):
    project.mkdir(parents=True, exist_ok=True)
    (project / "version.txt").write_text("0.1.0")
    (project / "adapter.py").write_text(
        script
        or """import pathlib, sys
action = sys.argv[1]
version = sys.argv[sys.argv.index('--version') + 1]
path = pathlib.Path('version.txt')
if action == 'prepare':
    path.write_text(version)
else:
    assert path.read_text() == version
"""
    )
    config = {
        "schema_version": 1,
        "command": [sys.executable, "adapter.py"],
        "metadata_files": ["version.txt"],
    }
    (project / rv.CONFIG).write_text(json.dumps(config))
    return rv.read_contract(project)


class VersionContractTests(unittest.TestCase):
    def setUp(self):
        self.fixture = GitFixture()
        self.addCleanup(self.fixture.close)
        self.root = self.fixture.work

    def run_adapter(self, contract, action="prepare", **kwargs):
        rv.run_adapter(self.root, contract, action, "demo-v1.2.3", **kwargs)

    def test_absent_contract_and_old_checkpoints_remain_supported(self):
        rv.require_contract({}, rv.read_contract(self.root))
        before = rv.snapshot(self.root)
        self.run_adapter(None)
        self.assertEqual(before, rv.snapshot(self.root))
        make_adapter(self.root)
        with self.assertRaisesRegex(ReleaseError, "changed"):
            rv.require_contract({}, rv.read_contract(self.root))

    def test_dirty_content_index_and_idempotency(self):
        contract = make_adapter(self.root)
        (self.root / "user.txt").write_text("existing untracked content")
        (self.root / "CHANGELOG.md").write_text("existing staged change")
        self.fixture.git(self.root, "add", "CHANGELOG.md")
        before = rv.snapshot(self.root)
        self.run_adapter(contract)
        self.run_adapter(contract, "check")
        after = rv.snapshot(self.root)
        self.run_adapter(contract)
        self.assertEqual(after, rv.snapshot(self.root))
        self.assertEqual(before[1:], after[1:])
        self.assertEqual(
            (self.root / "user.txt").read_text(), "existing untracked content"
        )

    def test_non_python_adapter_in_nested_project(self):
        project = self.root / "apps/demo"
        contract = make_adapter(project)
        (project / "adapter.sh").write_text("""set -eu
if [ "$1" = prepare ]; then printf '%s' "$3" > version.txt; else test "$(cat version.txt)" = "$3"; fi
""")
        config = {key: value for key, value in contract.items() if key != "sha256"}
        config["command"] = ["sh", "adapter.sh"]
        (project / rv.CONFIG).write_text(json.dumps(config))
        contract = rv.read_contract(project)
        rv.run_adapter(project, contract, "prepare", "demo-v1.2.3")
        rv.run_adapter(project, contract, "check", "demo-v1.2.3")
        self.assertEqual((project / "version.txt").read_text(), "1.2.3")

    def test_failure_timeout_and_read_only_check(self):
        for script, action, message in (
            ("raise SystemExit(3)", "prepare", "exit 3"),
            ("import time; time.sleep(60)", "prepare", "timed out"),
            (
                "from pathlib import Path; Path('version.txt').write_text('bad')",
                "check",
                "changed",
            ),
        ):
            with self.subTest(message=message):
                contract = make_adapter(self.root, script)
                with self.assertRaisesRegex(ReleaseError, message):
                    self.run_adapter(contract, action, timeout=0.1)

    def test_undeclared_content_index_and_ref_mutations_are_rejected(self):
        for script in (
            "from pathlib import Path; Path('user.txt').write_text('bad')",
            "import subprocess; subprocess.run(['git','add','version.txt'],check=True)",
            "import subprocess; subprocess.run(['git','tag','unexpected'],check=True)",
        ):
            with self.subTest(script=script):
                contract = make_adapter(self.root, script)
                with self.assertRaisesRegex(ReleaseError, "undeclared"):
                    self.run_adapter(contract)

    def test_paths_and_config_drift_are_rejected(self):
        for path in (
            "../version.txt",
            "/tmp/version.txt",
            ".git/config",
            "./version.txt",
            rv.CONFIG,
        ):
            config = {
                "schema_version": 1,
                "command": ["true"],
                "metadata_files": [path],
            }
            with self.subTest(path=path), self.assertRaises(ReleaseError):
                rv.parse(json.dumps(config).encode())
        contract = make_adapter(self.root)
        (self.root / rv.CONFIG).unlink()
        with self.assertRaisesRegex(ReleaseError, "changed"):
            self.run_adapter(contract)
        make_adapter(self.root)
        (self.root / "version.txt").unlink()
        (self.root / "version.txt").symlink_to(self.root / "CHANGELOG.md")
        with self.assertRaisesRegex(ReleaseError, "symlink"):
            rv.read_contract(self.root)

    def test_reviewed_revision_is_independent_of_caller_files(self):
        contract = make_adapter(self.root)
        self.fixture.git(self.root, "add", "-A")
        self.fixture.git(self.root, "commit", "-m", "Contract fixture")
        head = self.fixture.git_output(self.root, "rev-parse", "HEAD")
        (self.root / rv.CONFIG).unlink()
        self.assertEqual(rv.committed_contract(self.root, ".", head), contract)
        value = {"scope": {"project": "."}, "version_contract": None}
        adoption = rv.reviewed_contract(value, self.root, head)
        self.assertEqual(adoption["version_contract"], contract)
        self.assertEqual(adoption["version_contract_reconciliations"][0]["head"], head)

    def test_repository_and_metadata_hashes_do_not_read_whole_files(self):
        contract = make_adapter(self.root)
        (self.root / "model.bin").write_bytes(b"x" * 1024)
        original = Path.read_bytes

        def bounded_read(path):
            if path.name in {"model.bin", "version.txt", "index"}:
                raise AssertionError("Repository payloads must be hashed incrementally")
            return original(path)

        with patch.object(Path, "read_bytes", bounded_read):
            self.run_adapter(contract)
            self.run_adapter(contract, "check")


if __name__ == "__main__":
    unittest.main()
