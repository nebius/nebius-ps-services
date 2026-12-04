"""Setup-only unittest suite; mocked builds grant no build or product credit.

Run with unittest discover -s tests/slice021 -p test_build_qualification.py.
Keep this separate from the original product pytest collection.
"""

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import ExitStack, contextmanager, redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

__test__ = False

# Retained pip 26.3 refusal: only the ephemeral wheelhouse path is substituted.
REFUSAL_STDOUT = """Looking in links: {wheelhouse}

The conflict is caused by:
    The user requested setuptools==84.2.1
    The user requested (constraint) setuptools==84.2.1

Additionally, some packages in these conflicts have no matching distributions available for your environment:
    setuptools

To fix this you could try to:
1. loosen the range of package versions you've specified
2. remove package versions to allow pip to attempt to solve the dependency conflict

"""
REFUSAL_STDERR = """ERROR: Cannot install setuptools==84.2.1 because these package versions have conflicting dependencies.
ERROR: ResolutionImpossible: for help visit https://pip.pypa.io/en/latest/topics/dependency-resolution/#dealing-with-dependency-conflicts
"""
DIRECT_REFUSAL = "ERROR: No matching distribution found for setuptools==84.2.1\n"


class MissingWheelRefusalTests(unittest.TestCase):
    def setUp(self):
        # unittest discovery supplies this script directory on sys.path. Defer
        # its script-style imports so product pytest collection needs no setup.
        import build_qualification

        self.qualification = build_qualification
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.setup = self.root / "setup"
        wheels = self.setup / "wheels"
        wheels.mkdir(parents=True)
        self.contract = json.loads(Path(__file__).with_name("build-dependencies.json").read_text())
        # These are inert control fixtures, never claimed to be qualified wheels.
        self.wheel_bytes = {
            row["filename"]: row["name"].encode() for row in self.contract["wheels"]
        }
        for name, data in self.wheel_bytes.items():
            (wheels / name).write_bytes(data)
        self.removed = next(row for row in self.contract["wheels"] if row["name"] == "setuptools")
        self.copy = self.root / "copy"
        self.copy.mkdir()
        self.evidence = self.root / "evidence"
        self.evidence.mkdir()
        self.controls = self.root / "copy-controls"
        self.env = {
            "PIP_NO_INDEX": "1",
            "PIP_FIND_LINKS": str(wheels),
            "PIP_CONSTRAINT": str(self.setup / "build-constraints.txt"),
            "PIP_CONFIG_FILE": os.devnull,
        }
        Path(self.env["PIP_CONSTRAINT"]).write_text(
            "".join(f"{row['name']}=={row['version']}\n" for row in self.contract["wheels"])
        )
        self.stack.enter_context(patch.dict(os.environ, self.env))
        self.exit_code = 1
        self.stdout = REFUSAL_STDOUT
        self.stderr = REFUSAL_STDERR
        self.tamper_rejected = True
        self.commands = []
        self.install = None
        self.tampered_bytes = None
        self.isolated = MagicMock()
        self.isolated.path = str(self.root / "cleaned-isolation")
        self.isolated.python_executable = str(self.root / "isolated/bin/python")
        self.isolated.installed_versions.return_value = {}
        isolation = MagicMock()
        isolation.__enter__.return_value = self.isolated
        self.verifier = self.stack.enter_context(
            patch.object(
                self.qualification, "verify_wheelhouse", side_effect=self.verify_wheelhouse
            )
        )
        self.stack.enter_context(patch.object(self.qualification, "SETUP", self.setup))
        self.stack.enter_context(
            patch.object(self.qualification, "evidence_root", return_value=self.evidence)
        )
        self.stack.enter_context(patch.object(self.qualification, "exact_copy", self.exact_copy))
        self.stack.enter_context(patch.object(self.qualification, "build_one"))
        self.stack.enter_context(patch.object(self.qualification, "verify_copy"))
        self.stack.enter_context(
            patch.object(self.qualification, "safe_extract", return_value=self.copy)
        )
        self.stack.enter_context(patch.object(self.qualification, "command", self.command))
        self.stack.enter_context(
            patch.object(self.qualification, "DefaultIsolatedEnv", return_value=isolation)
        )
        # Validate fixtures outside assertRaises and the harness's tamper catch.
        self.addCleanup(self.assert_control_boundaries)

    @contextmanager
    def exact_copy(self, *args, **kwargs):
        yield self.copy, {}

    def verify_wheelhouse(self, path):
        if path.name == "tampered-wheel":
            self.tampered_bytes = {p.name: p.read_bytes() for p in path.iterdir()}
            if self.tamper_rejected:
                raise AssertionError("Tampered wheel")
        return self.contract

    def command(self, argv, *, cwd, evidence, label, env, **kwargs):
        self.commands.append(label)
        if label == "original-build-cli":
            output = self.controls / "cli-dist"
            output.mkdir()
            (output / "fixture.tar.gz").touch()
            (output / "fixture.whl").touch()
            return None
        missing = self.controls / "missing-wheel"
        self.install = (
            argv,
            cwd,
            evidence,
            env,
            kwargs,
            {p.name: p.read_bytes() for p in missing.iterdir()},
        )
        stdout = evidence / "missing-wheel-refusal.stdout"
        stderr = evidence / "missing-wheel-refusal.stderr"
        stdout.write_text(self.stdout.format(wheelhouse=missing))
        stderr.write_text(self.stderr)
        return {"exit_code": self.exit_code}, stdout, stderr

    def assert_control_boundaries(self):
        self.assertEqual(self.commands, ["original-build-cli", "missing-wheel-refusal"])
        self.assertIsNotNone(self.install)
        argv, cwd, evidence, env, kwargs, wheels = self.install
        self.assertEqual(
            argv,
            [
                sys.executable,
                "-m",
                "pip",
                "--python",
                self.isolated.python_executable,
                "install",
                "--no-deps",
                "--no-input",
                "setuptools==84.2.1",
            ],
        )
        self.assertEqual(cwd, self.controls)
        self.assertEqual(evidence, self.evidence)
        self.assertIsNone(kwargs["expected"])
        missing = self.controls / "missing-wheel"
        for key, value in self.env.items():
            self.assertEqual(env[key], str(missing) if key == "PIP_FIND_LINKS" else value)
        self.assertEqual(
            wheels,
            {k: v for k, v in self.wheel_bytes.items() if k != self.removed["filename"]},
        )
        if self.tampered_bytes is not None:
            self.assertNotEqual(self.tampered_bytes, self.wheel_bytes)

    def run_qualification(self):
        with redirect_stdout(io.StringIO()):
            self.qualification.main()

    def assert_refused(self):
        with self.assertRaises(AssertionError):
            self.run_qualification()
        self.assertFalse((self.evidence / "qualification.json").exists())

    def test_retained_pip_26_3_refusal(self):
        self.run_qualification()
        self.isolated.installed_versions.assert_called_with({"setuptools"})
        self.assertEqual(self.verifier.call_count, 2)
        receipt = json.loads((self.evidence / "qualification.json").read_text())
        self.assertTrue(receipt["missing_wheel_no_index_refusal"])
        self.assertTrue(receipt["tampered_before_installer"])
        self.assertEqual(receipt["scope"], "setup-only; no product credit")

    def test_direct_missing_distribution_refusal(self):
        self.stdout = ""
        self.stderr = DIRECT_REFUSAL
        self.run_qualification()
        self.isolated.installed_versions.assert_called_with({"setuptools"})

    def test_unrelated_installer_failure(self):
        self.stdout = "The user requested setuptools==84.2.1\n"
        self.stderr = "ERROR: Could not install packages due to an OSError: Permission denied\n"
        self.assert_refused()

    def test_resolution_impossible_alone_is_insufficient(self):
        self.stdout = "The user requested setuptools==84.2.1\n"
        self.assert_refused()

    def test_unavailability_with_unrelated_error(self):
        self.stderr = "ERROR: Could not install packages due to an OSError: Permission denied\n"
        self.assert_refused()

    def test_empty_diagnostic(self):
        self.stdout = self.stderr = ""
        self.assert_refused()

    def test_other_unavailable_distribution(self):
        self.stdout = REFUSAL_STDOUT.replace("\n    setuptools\n", "\n    packaging\n")
        self.assert_refused()

    def test_other_requested_version(self):
        self.stdout = REFUSAL_STDOUT.replace("84.2.1", "84.2.10")
        self.stderr = REFUSAL_STDERR.replace("84.2.1", "84.2.10")
        self.assert_refused()

    def test_direct_refusal_of_other_version(self):
        self.stdout = "The user requested setuptools==84.2.1\n"
        self.stderr = DIRECT_REFUSAL.replace("84.2.1", "84.2.10")
        self.assert_refused()

    def test_direct_refusal_of_other_distribution(self):
        self.stdout = "The user requested setuptools==84.2.1\n"
        self.stderr = DIRECT_REFUSAL.replace("setuptools", "packaging")
        self.assert_refused()

    def test_conflicting_constraint_is_not_missing_wheel_proof(self):
        self.stdout = REFUSAL_STDOUT.replace(
            "(constraint) setuptools==84.2.1", "(constraint) setuptools==83"
        )
        self.assert_refused()

    def test_success_exit_is_not_refusal(self):
        self.exit_code = 0
        self.assert_refused()

    def test_other_error_exit_is_not_refusal(self):
        self.exit_code = 2
        self.assert_refused()

    def test_distribution_must_remain_absent(self):
        self.stdout = ""
        self.stderr = DIRECT_REFUSAL
        self.isolated.installed_versions.return_value = {"setuptools": "84.2.1"}
        self.assert_refused()

    def test_other_installed_version_is_also_rejected(self):
        self.isolated.installed_versions.return_value = {"setuptools": "83"}
        self.assert_refused()

    def test_distribution_probe_failure_is_not_swallowed(self):
        self.isolated.installed_versions.side_effect = RuntimeError("metadata probe failed")
        with self.assertRaisesRegex(RuntimeError, "metadata probe failed"):
            self.run_qualification()
        self.assertFalse((self.evidence / "qualification.json").exists())

    def test_tamper_control_remains_independent(self):
        self.stdout = ""
        self.stderr = DIRECT_REFUSAL
        self.tamper_rejected = False
        self.assert_refused()
        self.assertEqual(self.verifier.call_count, 2)


if __name__ == "__main__":
    unittest.main()
