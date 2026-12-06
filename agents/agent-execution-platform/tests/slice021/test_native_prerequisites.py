"""Harness regressions, not product or cryptographic acceptance.

Run with unittest discover -s tests/slice021 -p test_native_prerequisites.py.
Synthetic executables are inspected but never executed. Native proof uses the
unchanged product tests with the independently pinned actual local executable.
"""

import importlib.util
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

__test__ = False
PROJECT = Path(__file__).resolve().parents[2]
NATIVE_CASE = (
    "tests.unit.test_foundation_contract",
    "test_role_artifact_composes_real_cosign_verification",
)


def login_driver():
    source = PROJECT / "tools/oidc-profile-validation/check.py"
    spec = importlib.util.spec_from_file_location("native_prerequisite_login_driver", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def report_bytes(*, outcome=None, native=True, duplicate=False):
    root = ET.Element("testsuites")
    suite = ET.SubElement(root, "testsuite")
    cases = [("tests.unit.test_model_policy_oracle", "test_regression")]
    if native:
        cases.append(NATIVE_CASE)
    if duplicate:
        cases.append(cases[-1])
    for classname, name in cases:
        case = ET.SubElement(suite, "testcase", classname=classname, name=name)
        if outcome and (classname, name) == NATIVE_CASE:
            ET.SubElement(case, outcome)
    return ET.tostring(root)


class NativePrerequisiteTests(unittest.TestCase):
    def setUp(self):
        import check

        self.specialist = check
        self.login = login_driver()
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.tool = self.root / "synthetic-tool-not-executed"
        self.tool.write_text("fixture bytes, not a trusted verifier")
        self.tool.chmod(0o500)

    def test_only_the_explicit_prerequisite_is_returned(self):
        for driver in (self.login, self.specialist):
            with (
                self.subTest(driver=driver.__name__),
                patch.dict(
                    os.environ,
                    {"AEP_COSIGN_EXECUTABLE": str(self.tool), "AEP_UNRELATED": "excluded"},
                    clear=True,
                ),
            ):
                self.assertEqual(
                    driver.native_test_environment(), {"AEP_COSIGN_EXECUTABLE": str(self.tool)}
                )

    def test_missing_relative_directory_symlink_and_nonexecutable_are_rejected(self):
        link = self.root / "tool-link"
        link.symlink_to(self.tool)
        plain = self.root / "nonexecutable"
        plain.write_bytes(b"fixture")
        plain.chmod(0o400)
        for driver in (self.login, self.specialist):
            error = self.login.StageFailure if driver is self.login else RuntimeError
            for value in (None, "relative-tool", str(self.root), str(link), str(plain)):
                with (
                    self.subTest(driver=driver.__name__, value=value),
                    patch.dict(
                        os.environ,
                        {} if value is None else {"AEP_COSIGN_EXECUTABLE": value},
                        clear=True,
                    ),
                    self.assertRaises(error),
                ):
                    driver.native_test_environment()

    def test_login_transport_survives_sanitization_only_for_backend_oracle(self):
        calls = []

        def original_run(*args, **kwargs):
            self.fail("The inherited adapter must own every launch")

        foundation = SimpleNamespace(run=original_run, web_inventory=lambda _: None)

        def validate(root, mode):
            self.assertEqual(mode, "all")
            self.assertNotIn("AEP_COSIGN_EXECUTABLE", os.environ)
            self.assertNotIn("AEP_UNRELATED", os.environ)
            foundation.run(
                root,
                "backend-independent-oracle",
                ["python", str(root / "tools/foundation-validation/check.py"), "_pytest"],
            )
            foundation.run(root, "backend-lint", ["ruff", "check"])

        foundation.validate = validate

        def command(root, stage, argv, diagnostics, work, **kwargs):
            calls.append((stage, argv, self.login.environment(root, work, kwargs.get("extra"))))

        supplied = {"AEP_COSIGN_EXECUTABLE": str(self.tool), "AEP_UNRELATED": "excluded"}
        with (
            patch.dict(os.environ, supplied, clear=True),
            patch.object(
                self.login, "load_module", return_value=SimpleNamespace(foundation=foundation)
            ),
            patch.object(self.login, "command", side_effect=command),
        ):
            self.login.inherited(self.root, SimpleNamespace(), self.root / "support")
            self.assertEqual(dict(os.environ), supplied)
        self.assertIs(foundation.run, original_run)
        for stage, argv, environment in calls:
            if stage == "inherited-backend-independent-oracle":
                self.assertEqual(environment["AEP_COSIGN_EXECUTABLE"], str(self.tool))
                self.assertEqual(
                    argv,
                    [
                        "python",
                        str(self.root / "tools/project-access-validation/check.py"),
                        "_pytest",
                        "--allow-unix-socket",
                    ],
                )
            else:
                self.assertNotIn("AEP_COSIGN_EXECUTABLE", environment)
            self.assertNotIn("AEP_UNRELATED", environment)
        self.assertEqual(
            sum(name == "inherited-backend-independent-oracle" for name, _, _ in calls), 1
        )

    def test_missing_prerequisite_prevents_login_and_specialist_launches(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(self.login, "load_module") as load,
            patch.object(self.specialist, "command") as command,
        ):
            with self.assertRaises(self.login.StageFailure):
                self.login.inherited(self.root, SimpleNamespace(), self.root)
            with self.assertRaises(RuntimeError):
                self.specialist.run_lane("backend", self.root)
        load.assert_not_called()
        command.assert_not_called()

    def test_specialist_regression_preserves_command_and_requires_native_result(self):
        contract = self.specialist.frozen_contract(
            "native-commands.json", "native-check-commands-candidate-0005.json"
        )
        identifiers = ("backend-oracles", "backend-regression", "backend-generator-controls")
        rows = [row for row in contract["commands"] if row["id"] in identifiers]
        fixture_contract = {"commands": rows, "suite_command_ids": {"backend": identifiers}}
        calls = []
        evidence = self.root / "evidence"
        evidence.mkdir()
        log = self.root / "synthetic-output"
        log.write_bytes(b"")

        def command(argv, *, label, env=None, **kwargs):
            calls.append((label, argv, env))
            if label == "backend-regression":
                report = Path(
                    next(
                        value.split("=", 1)[1] for value in argv if value.startswith("--junitxml=")
                    )
                )
                report.write_bytes(report_bytes())
            return 0, log, log

        with (
            patch.dict(
                os.environ, {"AEP_COSIGN_EXECUTABLE": str(self.tool), "AEP_UNRELATED": "excluded"}
            ),
            patch.object(self.specialist, "command", side_effect=command),
            patch.object(self.specialist, "collect", return_value=({"framework"}, {"native"})),
            patch.object(self.specialist, "frozen_contract", return_value=fixture_contract),
            patch.object(self.specialist, "framework_results", return_value={"framework"}),
            patch.object(self.specialist, "native_results", return_value={"native"}),
        ):
            result = self.specialist.run_lane("backend", evidence)
        self.assertEqual(result, {("backend", "framework"), ("backend", "native")})
        for label, argv, environment in calls:
            if label == "backend-regression":
                original = next(row["argv"] for row in rows if row["id"] == label)
                self.assertEqual(argv[:-1], original)
                self.assertEqual(environment["AEP_COSIGN_EXECUTABLE"], str(self.tool))
            else:
                self.assertNotIn("AEP_COSIGN_EXECUTABLE", environment or {})
            self.assertNotIn("AEP_UNRELATED", environment or {})

    def test_frontend_needs_no_native_backend_prerequisite(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(self.specialist, "command", side_effect=RuntimeError("setup reached")),
            self.assertRaisesRegex(RuntimeError, "setup reached"),
        ):
            self.specialist.run_lane("frontend", self.root)

    def test_regression_report_rejects_skipped_failed_missing_and_duplicate_proof(self):
        report = self.root / "results.xml"
        bad = [report_bytes(outcome=outcome) for outcome in ("skipped", "error", "failure")] + [
            report_bytes(native=False),
            report_bytes(duplicate=True),
            b"<testsuites />",
        ]
        for data in bad:
            with self.subTest(data=data):
                report.write_bytes(data)
                with self.assertRaises(AssertionError):
                    self.specialist.regression_results(report)
        report.write_bytes(report_bytes())
        self.specialist.regression_results(report)
