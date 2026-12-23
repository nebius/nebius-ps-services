#!/usr/bin/env python3
"""Ordinary verifier regressions using exact disposable no-SDLC catalogs."""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import verify_implement as verifier

CATALOG = verifier._sibling("implement_catalog")
ROOT = Path(__file__).resolve().parents[2]


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="implement-source-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.source = self.copy_catalog(self.root / "source")

    def copy_catalog(self, target):
        # Only explicitly selected installation comparisons need cross-owner files.
        files = CATALOG.SOURCE_FILES
        if target.name == "installed":
            self.copy_coverage(self.source)
            self.copy_coverage(target)
        for relative in files:
            path = target / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, path)
        return target

    def copy_coverage(self, target):
        for name in CATALOG.COVERAGE_FILES:
            path = target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, path)

    def test_stale_installed_spec_reader_fails_parity(self):
        installed = self.copy_catalog(self.root / "installed")
        (installed / "maintain-project-specs/scripts/project_specs_lib/coverage.py").write_text("# stale\n")
        result = self.run_cli("--installed-root", str(installed / "implement"))
        stages = {r["name"]: r["status"] for r in json.loads(result.stdout)["stages"]}
        self.assertEqual(stages["installed parity"], "FAIL")

    def run_cli(self, *args, catalog=None, env=None, isolated=True):
        base = self.source if catalog is None else catalog
        argv = [sys.executable, "-B"] + (["-I"] if isolated else [])
        return subprocess.run(
            argv + [str(base / "implement-test/scripts/verify_implement.py"), *args],
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_real_default_closure_runs_without_sdlc_worktree_or_shared_runtime(self):
        self.assertEqual(
            {p.name for p in self.source.iterdir()}, {"implement", "implement-test"}
        )
        self.assertFalse(
            (self.source / "implement/references/lead-workflow.md").exists()
        )
        self.assertFalse(
            (self.source / "implement/references/objective-contract.md").exists()
        )
        before = sorted(str(p.relative_to(self.source)) for p in self.source.rglob("*"))
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads(result.stdout)
        self.assertEqual(
            (summary["deterministic"], summary["live"], summary["lifecycle"]),
            ("PASS", "NOT_RUN", "UNCHANGED"),
        )
        self.assertEqual(summary["schema"], "implement-test/source-verification-v1")
        suites = {row["name"]: row for row in summary["stages"]
                  if row["name"] in verifier.TEST_SCRIPTS}
        self.assertEqual(set(suites), set(verifier.TEST_SCRIPTS))
        for row in suites.values():
            self.assertEqual(row["status"], "PASS")
            self.assertRegex(row["detail"], r"^[1-9]\d* tests; 0 failures; 0 errors; 0 skips$")
        self.assertEqual(
            before,
            sorted(str(p.relative_to(self.source)) for p in self.source.rglob("*")),
        )
        self.assertEqual({p.name for p in self.root.iterdir()}, {"source"})

    def test_explicit_installed_copy_parity_and_drift(self):
        installed = self.copy_catalog(self.root / "installed")
        args = ["--installed-root", str(installed / "implement")]
        self.assertEqual(self.run_cli(*args).returncode, 0)
        with (installed / "implement/README.md").open("a") as handle:
            handle.write("\nchanged\n")
        result = self.run_cli(*args)
        self.assertEqual(result.returncode, 1, result.stderr)
        summary = json.loads(result.stdout)
        self.assertEqual(
            next(
                row["status"]
                for row in summary["stages"]
                if row["name"] == "installed parity"
            ),
            "FAIL",
        )
        self.assertTrue(
            any(
                row["status"] == "NOT_RUN" and row["name"] in verifier.TEST_SCRIPTS
                for row in summary["stages"]
            )
        )

    def test_missing_declared_file_does_not_use_ambient_catalog(self):
        (self.source / "implement-test/scripts/implement_catalog.py").unlink()
        ambient = self.root / "ambient"
        ambient.mkdir()
        sentinel = self.root / "ambient-executed"
        (ambient / "implement_catalog.py").write_text(
            f"from pathlib import Path\nPath({str(sentinel)!r}).touch()\n"
        )
        result = self.run_cli(
            env={**os.environ, "PYTHONPATH": str(ambient)}, isolated=False
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(sentinel.exists())

    def test_missing_local_error_owner_does_not_use_ambient_module(self):
        (self.source / "implement-test/scripts/implement_errors.py").unlink()
        ambient = self.root / "ambient"
        ambient.mkdir()
        sentinel = self.root / "ambient-executed"
        (ambient / "implement_errors.py").write_text(
            f"from pathlib import Path\nPath({str(sentinel)!r}).touch()\n"
        )
        result = self.run_cli(
            env={**os.environ, "PYTHONPATH": str(ambient)}, isolated=False
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(sentinel.exists())

    def test_catalog_does_not_read_unselected_legacy_files(self):
        legacy = self.source / "sdlc-workflow-test"
        legacy.mkdir()
        (legacy / "SKILL.md").symlink_to(self.root / "absent")
        (self.source / "worktree").symlink_to(self.root / "absent")
        self.assertEqual(self.run_cli().returncode, 0)

    def test_missing_or_unsafe_source_fails_before_tests(self):
        for operation in ("missing", "symlink", "writable"):
            with self.subTest(operation=operation):
                other = self.copy_catalog(self.root / operation)
                target = other / "implement/README.md"
                if operation == "missing":
                    target.unlink()
                elif operation == "symlink":
                    target.unlink()
                    target.symlink_to(ROOT / "implement/README.md")
                else:
                    target.chmod(0o666)
                result = self.run_cli(catalog=other)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(json.loads(result.stdout)["deterministic"], "FAIL")

    def test_failed_and_empty_suite_cannot_pass(self):
        script = self.source / verifier.TEST_SCRIPTS[0]
        for source in (
            "",
            "import unittest\nclass Case(unittest.TestCase):\n def test_fail(self): self.fail('expected')\n",
        ):
            script.write_text(source)
            result = self.run_cli()
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertEqual(json.loads(result.stdout)["deterministic"], "FAIL")

    def test_source_receipt_cannot_satisfy_native_validation(self):
        with self.assertRaises(CATALOG.LifecycleError):
            CATALOG.validate_record(CATALOG.snapshot())
        self.assertFalse(
            any(
                name.startswith(("sdlc-", "worktree/")) for name in CATALOG.SOURCE_FILES
            )
        )

    def test_report_is_optional_private_and_never_overwrites(self):
        report = self.root / "reports/result.json"
        result = self.run_cli("--report", str(report))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(report.stat().st_mode & 0o777, 0o600)
        before = report.read_bytes()
        self.assertEqual(self.run_cli("--report", str(report)).returncode, 2)
        self.assertEqual(report.read_bytes(), before)
        link = self.root / "linked"
        link.symlink_to(report.parent, target_is_directory=True)
        self.assertEqual(
            self.run_cli("--report", str(link / "another.json")).returncode, 2
        )
        self.assertFalse((report.parent / "another.json").exists())

    def test_help_is_side_effect_free_and_removed_runtime_flags_fail(self):
        result = self.run_cli("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("--installed-root", result.stdout)
        self.assertNotIn("--worktree", result.stdout)
        self.assertEqual(self.run_cli("--worktree-source-root", ".").returncode, 2)
        self.assertEqual({p.name for p in self.root.iterdir()}, {"source"})

    def test_container_modifier_is_limited_to_start_and_continuation(self):
        skill = self.source / "implement/SKILL.md"
        original = skill.read_text()
        for command in (
            "$implement --test-in-container [implementation request]\n",
            "$implement continue --test-in-container [project-folder]\n",
            "$implement --continue --test-in-container [project-folder]\n",
            "$implement --continue --takeover --test-in-container [project-folder]\n",
        ):
            for replacement in ("", command * 2, "$implement status --test-in-container\n"):
                with self.subTest(command=command, replacement=replacement):
                    skill.write_text(original.replace(command, replacement))
                    self.assertEqual(verifier.contract(skill.parent)[0], "FAIL")

    def test_each_public_action_and_native_policy_is_required(self):
        skill = self.source / "implement/SKILL.md"
        original = skill.read_text()
        takeover = "$implement --continue --takeover [project-folder]\n"
        for replacement in ("", takeover * 2, "$implement --takeover [project-folder]\n"):
            skill.write_text(original.replace(takeover, replacement))
            self.assertEqual(verifier.contract(skill.parent)[0], "FAIL")
        skill.write_text(original)
        for action in ("continue", "progress-report", "status", "pause", "cancel", "--deliver", "--deliver --takeover"):
            command = f"$implement {action} [project-folder]\n"
            for replacement in ("", command * 2):
                with self.subTest(action=action, replacement=replacement):
                    skill.write_text(original.replace(command, replacement))
                    self.assertEqual(verifier.contract(skill.parent)[0], "FAIL")
        skill.write_text(
            original.replace(
                "disable-model-invocation: true", "disable-model-invocation: false"
            )
        )
        self.assertEqual(verifier.contract(skill.parent)[0], "FAIL")
        skill.write_text(original)
        metadata = skill.parent / "agents/openai.yaml"
        for text in (
            "# allow_implicit_invocation: false\npolicy:\n  allow_implicit_invocation: true\n",
            "policy:\n  allow_implicit_invocation: false\n  allow_implicit_invocation: false\n",
            "interface:\n  allow_implicit_invocation: false\n",
        ):
            metadata.write_text(text)
            self.assertEqual(verifier.contract(skill.parent)[0], "FAIL")

    def test_changed_physical_source_after_checks_is_rejected(self):
        original = CATALOG.snapshot()
        changed = {**original, "files": {**original["files"], "extra": "changed"}}
        with (
            patch.object(
                CATALOG, "snapshot", side_effect=[original, original, changed]
            ),
            patch.object(verifier, "run_profile", return_value=[]),
        ):
            result = verifier.verify(ROOT / "implement")
        self.assertEqual(result["deterministic"], "FAIL")

    def test_foreign_module_already_loaded_is_rejected(self):
        module = importlib.util.module_from_spec(
            importlib.util.spec_from_loader("implement_catalog", loader=None)
        )
        module.__file__ = str(self.root / "foreign.py")
        with patch.dict(sys.modules, {"implement_catalog": module}):
            with self.assertRaisesRegex(ImportError, "conflicting"):
                verifier._sibling("implement_catalog")

    def test_cleanup_reference_is_required_and_bound_in_installed_parity(self):
        installed = self.copy_catalog(self.root / "installed")
        relative = "implement/references/worktree-cleanup.md"
        self.assertIn(relative, CATALOG.SOURCE_FILES)
        (installed / relative).write_text("Changed cleanup policy\n")
        result = self.run_cli("--installed-root", str(installed / "implement"))
        self.assertEqual(result.returncode, 1, result.stderr)
        summary = json.loads(result.stdout)
        self.assertEqual(
            next(
                row["status"]
                for row in summary["stages"]
                if row["name"] == "installed parity"
            ),
            "FAIL",
        )
        (self.source / relative).unlink()
        self.assertNotEqual(self.run_cli().returncode, 0)

    def test_queue_code_and_reference_are_required_for_isolated_checks(self):
        for relative in (
            "implement/assets/hooks/implement_ready_queue.py",
            "implement/scripts/test_ready_queue.py",
            "implement/references/ready-queue.md",
        ):
            with self.subTest(relative=relative):
                self.assertIn(relative, CATALOG.SOURCE_FILES)
                path = self.source / relative
                original = path.read_bytes()
                path.unlink()
                try:
                    self.assertNotEqual(self.run_cli().returncode, 0)
                finally:
                    path.write_bytes(original)

    def test_queue_code_is_bound_in_installed_parity(self):
        installed = self.copy_catalog(self.root / "installed")
        path = installed / "implement/assets/hooks/implement_ready_queue.py"
        path.write_bytes(path.read_bytes() + b"\n# changed installed queue\n")
        result = self.run_cli("--installed-root", str(installed / "implement"))
        self.assertEqual(result.returncode, 1, result.stderr)
        summary = json.loads(result.stdout)
        self.assertEqual(next(row["status"] for row in summary["stages"]
                              if row["name"] == "installed parity"), "FAIL")

    def test_stale_heartbeat_state_fails_parity_without_loading_hooks(self):
        installed = self.copy_catalog(self.root / "installed")
        hook = installed / "implement/assets/hooks/implement_heartbeat_state.py"
        hook.write_text("raise AssertionError('never execute installed hook code')\n")
        self.assertNotEqual(
            CATALOG.snapshot(installed)["files"],
            CATALOG.snapshot(self.source)["files"],
            "stale heartbeat state was invisible to source comparison",
        )
        result = self.run_cli("--installed-root", str(installed / "implement"))
        self.assertEqual(result.returncode, 1, result.stderr)
        stages = {row["name"]: row["status"] for row in json.loads(result.stdout)["stages"]}
        self.assertEqual(stages["installed parity"], "FAIL")
        for script in verifier.TEST_SCRIPTS:
            self.assertEqual(stages[script], "NOT_RUN")


if __name__ == "__main__":
    unittest.main()
