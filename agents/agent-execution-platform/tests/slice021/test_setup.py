"""Setup-only regressions; provisioning is stubbed and grants no product credit.

Run with unittest discover -s tests/slice021 -p test_setup.py.
The interpreter probe executes in a real child process with controlled identity.
The lock-reader checks use a real empty virtualenv and synthetic package metadata.
Keep this separate from the original product pytest collection.
"""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from venv import EnvBuilder

__test__ = False


class SourceBindingTests(unittest.TestCase):
    def test_declared_sources_match_current_checkout(self):
        import common
        import setup

        self.assertEqual(setup.current_build_sources(setup.PROJECT), common.CURRENT_BUILD_SOURCES)
        contract = setup.frozen_contract(
            "build-dependencies.json", "build-dependencies-candidate-0001.json"
        )
        self.assertEqual(len(contract["wheels"]), 7)
        for key in ("source_lock", "source_pyproject"):
            row = contract[key]
            self.assertEqual(
                setup.digest((setup.PROJECT / row["path"]).read_bytes()),
                common.CURRENT_BUILD_SOURCES[row["path"]],
            )
            self.assertNotEqual(common.CURRENT_BUILD_SOURCES[row["path"]], row["sha256"])

    def test_drift_is_rejected_before_preparation_or_download(self):
        import setup

        contract = setup.frozen_contract(
            "build-dependencies.json", "build-dependencies-candidate-0001.json"
        )
        for changed in ("source_lock", "source_pyproject"):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                for key in ("source_lock", "source_pyproject"):
                    row = contract[key]
                    data = (setup.PROJECT / row["path"]).read_bytes()
                    (root / row["path"]).write_bytes(
                        data + (b"\n# drift\n" if key == changed else b"")
                    )
                with (
                    patch.object(setup, "PROJECT", root),
                    patch.object(setup, "safe_directory") as mkdir,
                    patch.object(setup.urllib.request, "build_opener") as opener,
                    self.assertRaises(AssertionError),
                ):
                    setup.prepare_wheels()
                mkdir.assert_not_called()
                opener.assert_not_called()

    def test_old_and_mixed_source_hashes_have_no_fallback(self):
        import common
        import setup

        historical = common.frozen_contract(
            "build-dependencies.json", "build-dependencies-candidate-0001.json"
        )
        old = {
            historical[key]["path"]: historical[key]["sha256"]
            for key in ("source_lock", "source_pyproject")
        }
        original_digest = common.digest
        original = {name: (setup.PROJECT / name).read_bytes() for name in old}
        for old_names in (set(old), {"pyproject.toml"}, {"uv.lock"}):
            with self.subTest(old_names=sorted(old_names)):

                def observed_digest(data, old_names=old_names):
                    # Simulate the exact historical hash observations; the frozen
                    # wheel-contract hash still uses its real original bytes.
                    for name in old_names:
                        if data == original[name]:
                            return old[name]
                    return original_digest(data)

                with (
                    patch.object(common, "digest", side_effect=observed_digest),
                    patch.object(setup, "safe_directory") as mkdir,
                    patch.object(setup.urllib.request, "build_opener") as opener,
                    self.assertRaisesRegex(AssertionError, "Current build input bytes changed"),
                ):
                    setup.prepare_wheels()
                mkdir.assert_not_called()
                opener.assert_not_called()

    def test_current_source_mode_and_symlink_drift_is_refused(self):
        import setup

        for changed in ("pyproject.toml", "uv.lock"):
            for mutation in ("mode", "symlink"):
                with (
                    self.subTest(changed=changed, mutation=mutation),
                    tempfile.TemporaryDirectory() as directory,
                ):
                    root = Path(directory)
                    for name in ("pyproject.toml", "uv.lock"):
                        (root / name).write_bytes((setup.PROJECT / name).read_bytes())
                        (root / name).chmod(0o644)
                    target = root / changed
                    if mutation == "mode":
                        target.chmod(0o600)
                    else:
                        saved = root / "same-bytes"
                        target.rename(saved)
                        target.symlink_to(saved.name)
                    with (
                        patch.object(setup, "PROJECT", root),
                        patch.object(setup, "safe_directory") as mkdir,
                        patch.object(setup.urllib.request, "build_opener") as opener,
                        self.assertRaises(AssertionError),
                    ):
                        setup.prepare_wheels()
                    mkdir.assert_not_called()
                    opener.assert_not_called()

    def test_invalid_current_sources_refuse_environment_acceptance_before_children(self):
        import setup

        for lane in ("backend", "all"):
            with (
                self.subTest(lane=lane),
                patch.object(setup, "current_build_sources", side_effect=AssertionError),
                patch.object(setup, "source_identity") as identity,
                patch.object(setup, "command") as command,
                self.assertRaises(AssertionError),
            ):
                setup.inspect_environment(lane, Path("unused"))
            identity.assert_not_called()
            command.assert_not_called()


class SetupInterpreterTests(unittest.TestCase):
    def setUp(self):
        import setup

        self.setup = setup
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.evidence = self.root / "evidence"
        self.evidence.mkdir()
        self.events = []
        self.child_identity = {}
        self.outer = SimpleNamespace(
            argv=["setup.py", "prepare", "all"],
            executable="/fixture/python 3.12/bin/python",
            version_info=(3, 12, 9),
            implementation=SimpleNamespace(name="cpython"),
        )
        for name, value in (
            ("sys", self.outer),
            ("PROJECT", self.root),
            ("SETUP", self.root / "setup"),
        ):
            self.stack.enter_context(patch.object(setup, name, value))
        self.evidence_root = self.stack.enter_context(
            patch.object(setup, "evidence_root", return_value=self.evidence)
        )
        self.inventory = self.stack.enter_context(patch.object(setup, "inventory"))
        self.assert_inventory = self.stack.enter_context(patch.object(setup, "assert_inventory"))
        self.safe_directory = self.stack.enter_context(patch.object(setup, "safe_directory"))
        self.wheels = self.stack.enter_context(
            patch.object(setup, "prepare_wheels", side_effect=self.prepare_wheels)
        )
        self.stack.enter_context(patch.object(setup, "command", side_effect=self.command))
        self.sources = self.stack.enter_context(patch.object(setup, "current_build_sources"))
        self.stack.enter_context(patch.object(setup, "build_environment", return_value={}))
        self.stack.enter_context(patch.object(setup, "qualification_binding", return_value={}))
        self.stack.enter_context(patch.object(setup, "require_qualification"))
        self.stack.enter_context(
            patch.object(setup, "type_inclusion", side_effect=lambda _: self.events.append("types"))
        )
        self.actual = {
            "sources": {},
            "backend": {},
            "node": "",
            "npm": "",
            "frontend": {},
            "frontend-generator": {},
            "design": {},
        }
        self.inspect = self.stack.enter_context(
            patch.object(setup, "inspect_environment", return_value=self.actual)
        )
        self.verify = self.stack.enter_context(patch.object(setup, "verify_prepared"))
        self.writes = self.stack.enter_context(patch.object(setup, "private_write"))

    def prepare_wheels(self):
        self.events.append("wheels")
        return {"wheels": [{"filename": "fixture.whl"}]}

    def command(self, argv, **kwargs):
        self.events.append((argv, kwargs))
        if argv[1:3] == ["-B", "-c"]:
            # Run the actual emitted probe, not a duplicate validation rule.
            # Only interpreter identity is synthetic; no uv/npm or downloads run.
            venv = Path(argv[0]).parent.parent
            identity = {
                "version_info": [3, 12, 9],
                "implementation": "cpython",
                "prefix": str(venv),
                "base_prefix": str(self.root / "base-python"),
                **self.child_identity.get(venv, {}),
            }
            script = (
                "import json,sys,types\n"
                f"identity=json.loads({json.dumps(identity)!r})\n"
                "sys.version_info=tuple(identity['version_info'])\n"
                "sys.implementation=types.SimpleNamespace(**{**vars(sys.implementation), 'name':identity['implementation']})\n"
                "sys.prefix=identity['prefix']; sys.base_prefix=identity['base_prefix']\n" + argv[3]
            )
            result = subprocess.run(
                [sys.executable, "-B", "-c", script, *argv[4:]],
                capture_output=True,
                check=False,
            )
            if result.returncode:
                raise subprocess.CalledProcessError(
                    result.returncode, argv, result.stdout, result.stderr
                )
        return {"exit_code": 0}, self.evidence / "stdout", self.evidence / "stderr"

    def run_setup(self, mode="prepare", lane="all"):
        self.outer.argv[1:] = [mode, lane]
        with redirect_stdout(io.StringIO()):
            self.setup.main()

    def commands(self):
        return [item for item in self.events if isinstance(item, tuple)]

    def assert_no_preparation(self):
        self.assertEqual(self.events, [])
        self.evidence_root.assert_not_called()
        self.inventory.assert_not_called()
        self.safe_directory.assert_not_called()
        self.writes.assert_not_called()
        self.inspect.assert_not_called()

    def test_wrong_outer_version_refused_before_any_provisioning(self):
        for version in ((3, 11, 9), (3, 13, 0), (3, 14, 0)):
            for lane in ("backend", "frontend", "all"):
                with self.subTest(version=version, lane=lane):
                    self.outer.version_info = version
                    with self.assertRaisesRegex(AssertionError, "CPython 3.12"):
                        self.run_setup(lane=lane)
                    self.assert_no_preparation()

    def test_invalid_current_sources_refuse_prepare_or_verify_before_any_effects(self):
        self.sources.side_effect = AssertionError("Current build input bytes changed")
        for mode in ("prepare", "verify"):
            for lane in ("backend", "all"):
                with self.subTest(mode=mode, lane=lane), self.assertRaises(AssertionError):
                    self.run_setup(mode, lane)
                self.assert_no_preparation()

    def test_non_cpython_outer_refused_before_any_provisioning(self):
        self.outer.implementation.name = "pypy"
        with self.assertRaisesRegex(AssertionError, "CPython 3.12"):
            self.run_setup()
        self.assert_no_preparation()

    def test_both_syncs_select_exact_outer_executable_without_python_downloads(self):
        self.run_setup()
        syncs = [item for item in self.commands() if item[0][:2] == ["uv", "sync"]]
        self.assertEqual(len(syncs), 2)
        for argv, kwargs in syncs:
            self.assertIn("--python", argv)
            self.assertEqual(argv[argv.index("--python") + 1], self.outer.executable)
            self.assertIn("--no-python-downloads", argv)
            self.assertIn("--locked", argv)
            self.assertNotIn("UV_OFFLINE", kwargs["env"])
        self.assertIn("--no-install-project", syncs[0][0])
        self.assertEqual(syncs[1][0][syncs[1][0].index("--project") + 1], "tools/design-validation")
        commands = self.commands()
        for sync, venv in zip(
            syncs,
            (self.root / ".venv", self.root / "tools/design-validation/.venv"),
            strict=True,
        ):
            probe, kwargs = commands[commands.index(sync) + 1]
            self.assertEqual(probe[:3], [str(venv / "bin/python"), "-B", "-c"])
            self.assertIn(str(venv), probe[4:])
            self.assertEqual(kwargs["env"]["UV_OFFLINE"], "1")
        self.inspect.assert_called_once_with("all", self.evidence)
        self.assert_inventory.assert_called_once_with(self.inventory.return_value)
        self.verify.assert_called_once_with("all", self.actual)

    def assert_bad_child_refused(self, relative, identity, reason="CPython 3.12 required"):
        self.child_identity[self.root / relative] = identity
        with self.assertRaises(subprocess.CalledProcessError) as raised:
            self.run_setup()
        self.assertIn(f"AssertionError: {reason}", raised.exception.stderr.decode())
        commands = self.commands()
        self.assertEqual(
            commands[-1][0][:3], [str(self.root / relative / "bin/python"), "-B", "-c"]
        )
        self.assertEqual(commands[-2][0][:2], ["uv", "sync"])
        self.inspect.assert_not_called()
        self.verify.assert_not_called()
        self.writes.assert_not_called()

    def test_backend_wrong_python_refused_before_build_tools(self):
        self.assert_bad_child_refused(".venv", {"version_info": [3, 13, 0]})

    def test_design_wrong_python_refused_before_recording(self):
        self.assert_bad_child_refused("tools/design-validation/.venv", {"version_info": [3, 13, 0]})

    def test_backend_wrong_prefix_refused_before_build_tools(self):
        self.assert_bad_child_refused(
            ".venv", {"prefix": str(self.root / "other/.venv")}, "Unexpected virtualenv prefix"
        )

    def test_design_wrong_prefix_refused_before_recording(self):
        self.assert_bad_child_refused(
            "tools/design-validation/.venv",
            {"prefix": str(self.root / ".venv")},
            "Unexpected virtualenv prefix",
        )

    def test_backend_non_cpython_refused(self):
        self.assert_bad_child_refused(".venv", {"implementation": "pypy"})

    def test_design_non_cpython_refused(self):
        self.assert_bad_child_refused("tools/design-validation/.venv", {"implementation": "pypy"})

    def test_backend_lane_only_provisions_backend(self):
        self.run_setup(lane="backend")
        commands = self.commands()
        self.assertEqual(sum(argv[:2] == ["uv", "sync"] for argv, _ in commands), 1)
        self.assertFalse(any(argv[0] == "npm" for argv, _ in commands))
        self.inspect.assert_called_once_with("backend", self.evidence)

    def test_frontend_lane_does_not_provision_python(self):
        self.run_setup(lane="frontend")
        self.assertEqual([argv[:2] for argv, _ in self.commands()], [["npm", "ci"], ["npm", "ci"]])
        self.wheels.assert_not_called()
        self.inspect.assert_called_once_with("frontend", self.evidence)

    def test_verify_retains_identity_checks_without_provisioning(self):
        for lane in ("backend", "frontend", "all"):
            with self.subTest(lane=lane):
                self.run_setup(mode="verify", lane=lane)
                self.assertEqual(self.events, [])
                self.safe_directory.assert_not_called()
                self.inspect.assert_called_with(lane, self.evidence)
                self.assert_inventory.assert_called_with(self.inventory.return_value)
                self.verify.assert_called_with(lane, self.actual)
                self.assertEqual(self.writes.call_args.args[0], self.evidence / "identity.json")
        self.assertEqual(self.writes.call_count, 3)

    def test_verify_rejects_identity_drift_without_preparation(self):
        self.verify.side_effect = AssertionError("Prepared identity or source lock drift")
        with self.assertRaisesRegex(AssertionError, "identity or source lock drift"):
            self.run_setup(mode="verify")
        self.assertEqual(self.events, [])
        self.safe_directory.assert_not_called()
        self.writes.assert_not_called()


class PythonProbeTests(unittest.TestCase):
    def setUp(self):
        import setup

        self.setup = setup
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.evidence = self.root / "evidence"
        self.evidence.mkdir()
        self.stack.enter_context(patch.object(setup, "PROJECT", self.root))

    def test_real_venv_identity_is_recorded_without_installing_packages(self):
        target = self.root / ".venv"
        EnvBuilder(with_pip=False).create(target)
        with redirect_stdout(io.StringIO()):
            self.setup.verify_python(target, self.evidence, "python-probe")
        identity = json.loads((self.evidence / "python-probe.stdout").read_bytes())
        self.assertEqual(Path(identity["prefix"]).resolve(), target)
        self.assertTrue(identity["python"].startswith("3.12."))
        receipt = json.loads((self.evidence / "python-probe.json").read_bytes())
        self.assertEqual(receipt["exit_code"], 0)
        self.assertEqual(receipt["argv"][0], str(target / "bin/python"))

    def test_executable_outside_expected_venv_is_rejected(self):
        target = self.root / ".venv"
        (target / "bin").mkdir(parents=True)
        (target / "bin/python").symlink_to(sys.executable)
        with redirect_stdout(io.StringIO()), self.assertRaises(subprocess.CalledProcessError):
            self.setup.verify_python(target, self.evidence, "python-probe")
        diagnostic = (self.evidence / "python-probe.stderr").read_text()
        self.assertIn("AssertionError: Unexpected virtualenv prefix", diagnostic)
        receipt = json.loads((self.evidence / "python-probe.json").read_bytes())
        self.assertEqual(receipt["exit_code"], 1)


class BackendLockIdentityTests(unittest.TestCase):
    def setUp(self):
        import common
        import setup

        self.setup = setup
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.evidence = self.root / "evidence"
        self.evidence.mkdir()
        self.venv = self.root / ".venv"
        EnvBuilder(with_pip=False).create(self.venv)
        self.site = self.venv / "lib/python3.12/site-packages"
        self.assertTrue(self.site.is_dir())
        source = self.root / "src/ai_support"
        source.mkdir(parents=True)
        (source / "__init__.py").write_text("")
        (source / "contracts.py").write_text("")
        self.project = self.root / "pyproject.toml"
        self.project.write_text(
            '[project]\nname = "agent-execution-platform"\ndynamic = ["version"]\n'
        )
        self.local_entry = (
            '[[package]]\nname = "agent-execution-platform"\nsource = { editable = "." }\n'
        )
        self.external_entries = (
            '[[package]]\nname = "setuptools"\nversion = "84.2.1"\n'
            '[[package]]\nname = "example-dependency"\nversion = "1.2.3"\n'
        )
        self.add_distribution("setuptools", "84.2.1")
        self.add_distribution("example_dependency", "1.2.3")
        self.stack.enter_context(patch.object(common, "PROJECT", self.root))
        self.stack.enter_context(patch.object(setup, "PROJECT", self.root))
        self.stack.enter_context(patch.object(setup, "SETUP", self.root / "setup"))
        self.stack.enter_context(patch.object(setup, "source_identity", return_value={}))
        # These synthetic lock-parser fixtures intentionally vary their bytes.
        # Exact current-source admission is exercised separately above.
        self.stack.enter_context(patch.object(setup, "current_build_sources"))
        self.stack.enter_context(
            patch.object(
                setup,
                "verify_wheelhouse",
                return_value={"wheels": [{"name": "setuptools", "version": "84.2.1"}]},
            )
        )

    def add_distribution(self, name, version):
        directory = self.site / f"{name}-{version}.dist-info"
        directory.mkdir()
        (directory / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
        )

    def inspect(self):
        lock = self.root / "uv.lock"
        lock.write_text(self.local_entry + self.external_entries)
        before = lock.read_bytes()
        try:
            with redirect_stdout(io.StringIO()):
                return self.setup.inspect_environment("backend", self.evidence)
        except subprocess.CalledProcessError as exc:
            exc.add_note((self.evidence / "python-identity.stderr").read_text())
            raise
        finally:
            self.assertEqual(lock.read_bytes(), before)

    def assert_refused(self, diagnostic):
        with self.assertRaises(subprocess.CalledProcessError) as raised:
            self.inspect()
        self.assertEqual(raised.exception.returncode, 1)
        self.assertIn(diagnostic, (self.evidence / "python-identity.stderr").read_text())

    def test_dynamic_local_root_without_version_accepts_exact_dependencies(self):
        result = self.inspect()
        self.assertEqual(
            result["backend"]["dependencies"],
            {"setuptools": "84.2.1", "example-dependency": "1.2.3"},
        )
        self.assertEqual(result["backend"]["prefix"], str(self.venv))

    def test_dotted_installed_name_matches_locked_hyphen(self):
        # Retained setup failure: metadata says boolean.py, uv.lock says boolean-py.
        self.external_entries += '[[package]]\nname = "boolean-py"\nversion = "5.0"\n'
        self.add_distribution("boolean.py", "5.0")
        result = self.inspect()
        self.assertEqual(result["backend"]["dependencies"]["boolean-py"], "5.0")
        self.assertNotIn("boolean.py", result["backend"]["dependencies"])

    def test_installed_names_collapse_mixed_separator_runs_and_case(self):
        metadata = self.site / "example_dependency-1.2.3.dist-info/METADATA"
        metadata.write_text(
            metadata.read_text().replace("example_dependency", "ExAmPlE-._..Dependency")
        )
        result = self.inspect()
        self.assertEqual(result["backend"]["dependencies"]["example-dependency"], "1.2.3")

    def test_locked_names_use_the_same_normalization(self):
        self.external_entries = self.external_entries.replace(
            'name = "example-dependency"', 'name = "ExAmPlE.-__Dependency"'
        )
        result = self.inspect()
        self.assertEqual(result["backend"]["dependencies"]["example-dependency"], "1.2.3")

    def test_dotted_installed_dependency_version_drift_is_rejected(self):
        self.external_entries += '[[package]]\nname = "boolean-py"\nversion = "5.0"\n'
        self.add_distribution("boolean.py", "5.1")
        self.assert_refused("AssertionError: boolean-py")

    def test_dotted_unlocked_distribution_is_rejected(self):
        self.add_distribution("boolean.py", "5.0")
        self.assert_refused("AssertionError: boolean-py")

    def test_dotted_local_project_is_not_exempted_from_version_checks(self):
        self.add_distribution("agent.execution.platform", "1.0.0")
        self.assert_refused("AssertionError: agent-execution-platform")

    def test_versionless_external_dependency_is_rejected(self):
        self.external_entries = self.external_entries.replace('version = "1.2.3"\n', "")
        self.assert_refused("Invalid versionless lock entry: example-dependency")

    def test_uninstalled_versionless_dependency_is_also_rejected(self):
        self.external_entries += '[[package]]\nname = "uninstalled-dependency"\n'
        self.assert_refused("Invalid versionless lock entry: uninstalled-dependency")

    def test_wrong_local_project_name_is_rejected(self):
        self.local_entry = self.local_entry.replace("agent-execution-platform", "other-project")
        self.assert_refused("Invalid versionless lock entry: other-project")

    def test_wrong_pyproject_identity_is_rejected(self):
        self.project.write_text('[project]\nname = "other-project"\ndynamic = ["version"]\n')
        self.assert_refused("Invalid versionless lock entry: agent-execution-platform")

    def test_wrong_editable_source_is_rejected(self):
        self.local_entry = self.local_entry.replace('editable = "."', 'editable = "../other"')
        self.assert_refused("Invalid versionless lock entry: agent-execution-platform")

    def test_virtual_source_is_rejected(self):
        self.local_entry = self.local_entry.replace("editable", "virtual")
        self.assert_refused("Invalid versionless lock entry: agent-execution-platform")

    def test_missing_local_source_is_rejected(self):
        self.local_entry = self.local_entry.replace('source = { editable = "." }\n', "")
        self.assert_refused("Invalid versionless lock entry: agent-execution-platform")

    def test_missing_dynamic_version_is_rejected(self):
        self.project.write_text('[project]\nname = "agent-execution-platform"\n')
        self.assert_refused("Invalid versionless lock entry: agent-execution-platform")

    def test_static_project_version_does_not_allow_versionless_root(self):
        with self.project.open("a") as stream:
            stream.write('version = "1.0.0"\n')
        self.assert_refused("Invalid versionless lock entry: agent-execution-platform")

    def test_installed_dependency_version_drift_is_rejected(self):
        metadata = self.site / "example_dependency-1.2.3.dist-info/METADATA"
        metadata.write_text(metadata.read_text().replace("1.2.3", "1.2.4"))
        self.assert_refused("AssertionError: example-dependency")

    def test_installed_unlocked_dependency_is_rejected(self):
        self.add_distribution("unexpected_dependency", "1.0.0")
        self.assert_refused("AssertionError: unexpected-dependency")

    def test_installed_local_project_is_not_exempted_from_version_checks(self):
        self.add_distribution("agent_execution_platform", "1.0.0")
        self.assert_refused("AssertionError: agent-execution-platform")

    def test_source_build_metadata_is_not_an_installed_distribution(self):
        metadata = self.root / "src/agent_execution_platform.egg-info"
        metadata.mkdir()
        (metadata / "PKG-INFO").write_text(
            "Metadata-Version: 2.1\nName: agent-execution-platform\nVersion: 1.0.0\n"
        )
        result = self.inspect()
        self.assertNotIn("agent-execution-platform", result["backend"]["dependencies"])

    def test_exact_build_wheel_version_is_still_required(self):
        self.external_entries += '[[package]]\nname = "setuptools"\nversion = "84.2.2"\n'
        metadata = self.site / "setuptools-84.2.1.dist-info/METADATA"
        metadata.write_text(metadata.read_text().replace("84.2.1", "84.2.2"))
        self.assert_refused("AssertionError: setuptools")


if __name__ == "__main__":
    unittest.main()
