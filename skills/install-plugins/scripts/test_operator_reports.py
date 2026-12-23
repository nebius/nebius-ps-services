"""CLI completion prose preserves the machine report and lifecycle outcomes."""
import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import install_plugins as installer
from plugin_native import InstallError


class OperatorReportTests(unittest.TestCase):
    def invoke(self, action, rows):
        output = {"agent": "codex", "action": action, "results": rows}
        stdout, stderr = io.StringIO(), io.StringIO()
        options = {
            "install": ["--local", "."], "update": ["--update", "one@fixture"],
            "check": ["--check", "one@fixture"], "remove": ["--remove", "one@fixture"],
        }
        with patch.object(installer, "run", return_value=output), patch.dict(
            os.environ, {"INSTALL_PLUGINS_SNAPSHOT": str(Path(installer.__file__).parent.resolve())}
        ), redirect_stdout(stdout), redirect_stderr(stderr):
            code = installer.main(options[action])
        self.assertEqual(json.loads(stdout.getvalue()), output)
        return code, stderr.getvalue()

    def test_package_success_never_implies_runtime_activation(self):
        for action, status, message in (
            ("install", "installed", "Package installed"),
            ("update", "updated", "Package updated"),
            ("install", "unchanged", "Package already matches the selected source"),
            ("check", "installed", "Installed package inspected; no changes made"),
        ):
            with self.subTest(action=action, status=status):
                code, report = self.invoke(action, [{"plugin": "one@fixture", "status": status,
                    "activation": "not_observed", "reload": "new_session_required"}])
                self.assertEqual(code, 0)
                self.assertIn(message, report)
                self.assertIn("Runtime activation remains unverified", report)
                self.assertIn("fresh host session", report)
                self.assertEqual(report.count("one@fixture"), 1)
                if action == "check":
                    self.assertNotIn("Package installed", report)

    def test_hook_review_and_runtime_limitations_are_visible_on_stderr(self):
        for action, values, expected in (
            ("install", {"hook_trust": "native_review_not_verified"}, "--trust-and-enable-hooks"),
            ("check", {"hook_completion": "unavailable"}, "Hook inspection unavailable"),
            ("check", {"hook_trust": "review_required"}, "/hooks"),
            ("check", {"hook_enablement": "disabled"}, "disabled"),
            ("install", {"hook_completion": "complete", "hook_runtime_reload": "requested"}, "reload requested"),
            ("install", {"hook_completion": "complete", "hook_runtime_reload": "new_session_required"}, "separate server"),
        ):
            with self.subTest(action=action, expected=expected):
                code, text = self.invoke(action, [{"plugin": "one@fixture", "status": "installed",
                                                  "hook_handlers": 1, **values}])
                self.assertEqual(code, 0)
                self.assertIn(expected, text)

    def test_incomplete_hook_setup_retains_package_success_and_failure_exit(self):
        code, report = self.invoke("install", [{"plugin": "one@fixture", "status": "installed",
            "activation": "not_observed", "hook_completion": "incomplete"}])
        self.assertEqual(code, 1)
        self.assertIn("Package installed", report)
        self.assertIn("Requested hook setup is incomplete", report)
        self.assertIn("Runtime activation remains unverified", report)

    def test_application_result_is_independent_of_delivery_and_activation(self):
        for state, exit_code, text in [
            ({"status": "incomplete", "code": "APPLICATION_BUSY"}, 1, "Package retained"),
            ({"status": "upgraded", "previous": 1, "expected": 2}, 0, "upgraded from 1 to 2"),
            ({"status": "not_authorized"}, 0, "state skipped"),
        ]:
            code, summary = self.invoke("install", [
                {"plugin": "one@fixture", "status": "unchanged", "application_state": state,
                 "reload": "new_session_required"}])
            self.assertEqual(code, exit_code)
            self.assertIn(text, summary)
            self.assertIn("activation remains unverified", summary)
            if state["status"] == "upgraded":
                self.assertIn("Start a fresh host session", summary)
            else:
                self.assertNotIn("Start a fresh host session", summary)
                self.assertIn("before reloading", summary)

    def test_unresolved_server_pause_is_nonzero_despite_delivery(self):
        code, message = self.invoke("install", [
            {"plugin": "one@fixture", "status": "installed", "reload": "new_session_required",
             "mcp_pause": {"server": "fixture", "status": "recovery_required"}},
        ])
        self.assertEqual(code, 1)
        self.assertIn("MCP recovery required", message)
        self.assertNotIn("Start a fresh host session", message)

    def test_busy_preflight_blocks_host_restart_advice_for_sibling_packages(self):
        code, summary = self.invoke("install", [
            {"plugin": "one@fixture", "status": "failed", "code": "APPLICATION_BUSY"},
            {"plugin": "two@fixture", "status": "installed", "reload": "new_session_required"},
        ])
        self.assertEqual(code, 1)
        self.assertIn("Application preflight blocked", summary)
        self.assertIn("consider --pause-mcp", summary)
        self.assertIn("two@fixture: Package installed", summary)
        self.assertIn("before reloading", summary)
        self.assertNotIn("Start a fresh host session", summary)

    def test_busy_update_after_pause_reports_restoration_without_circular_advice(self):
        failure = InstallError("APPLICATION_BUSY", "Busy", details={"mcp_pause": {"status": "restored"}})
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(installer, "run", side_effect=failure), patch.dict(
            os.environ, {"INSTALL_PLUGINS_SNAPSHOT": str(Path(installer.__file__).parent.resolve())}
        ), redirect_stdout(stdout), redirect_stderr(stderr):
            code = installer.main(["--update", "one@fixture", "--pause-mcp"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(stdout.getvalue())["details"], failure.details)
        self.assertIn("MCP setting restored", stderr.getvalue())
        self.assertIn("other clients", stderr.getvalue())
        self.assertNotIn("consider --pause-mcp", stderr.getvalue())

    def test_pending_pause_blocks_reload_advice_for_all_siblings(self):
        for error in ("MCP_PAUSE_PENDING", "MCP_PAUSE_UNVERIFIED"):
            with self.subTest(error=error):
                code, summary = self.invoke("install", [
                    {"plugin": "one@fixture", "status": "failed", "code": error},
                    {"plugin": "two@fixture", "status": "unchanged", "reload": "new_session_required"},
                    {"plugin": "three@fixture", "status": "installed", "reload": "new_session_required",
                     "mcp_pause": {"status": "restored"}},
                ])
                self.assertEqual(code, 1)
                self.assertIn("MCP pause", summary)
                self.assertIn("before reloading", summary)
                self.assertNotIn("fresh host session", summary)
                self.assertNotIn("in a fresh session", summary)

    def test_partial_failure_does_not_hide_success_or_missing_dependency(self):
        code, report = self.invoke("install", [
            {"plugin": "one@fixture", "status": "installed", "activation": "not_observed",
             "missing_mcp_dependencies": ["fixture-server"]},
            {"plugin": "two@fixture", "status": "failed"},
        ])
        self.assertEqual(code, 1)
        self.assertIn("one@fixture: Package installed", report)
        self.assertIn('Missing MCP launch dependencies: "fixture-server"', report)
        self.assertIn("two@fixture: Package operation failed", report)

    def test_inspection_failure_and_removal_do_not_claim_installation(self):
        for action, status, message, expected_code in (
            ("check", "inspection_unavailable", "Inspection unavailable", 1),
            ("check", "native_builtin", "Host-managed builtin; no package changes made", 0),
            ("remove", "removed", "Package removed; persistent data preserved", 0),
            ("remove", "already_absent", "Package already absent", 0),
        ):
            with self.subTest(status=status):
                code, report = self.invoke(action, [{"plugin": "one@fixture", "status": status}])
                self.assertEqual(code, expected_code)
                self.assertIn(message, report)
                self.assertNotIn("Package installed", report)
                self.assertNotIn("Runtime activation", report)

    def test_preflight_failure_keeps_json_error_and_nonzero_exit(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(installer, "run", side_effect=InstallError("FIXTURE", "Safe refusal")), \
                redirect_stdout(stdout), redirect_stderr(stderr):
            code = installer.main(["--check", "one@fixture"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(stdout.getvalue())["code"], "FIXTURE")
        self.assertIn("Package operation failed", stderr.getvalue())

    def test_manifest_labels_cannot_inject_terminal_controls(self):
        label = "fixture\nPackage installed\x1b[2J"
        code, report = self.invoke("install", [{"plugin": "one@fixture", "status": "installed",
            "missing_mcp_dependencies": [label]}])
        self.assertEqual(code, 0)
        self.assertNotIn(label, report)
        self.assertNotIn("\x1b", report)
        self.assertEqual(len(report.splitlines()), 1)
        self.assertIn(json.dumps(label), report)

    def test_unavailable_stderr_preserves_single_json_and_completed_exit(self):
        class UnavailableStderr(io.StringIO):
            def write(self, value):
                raise OSError("stderr unavailable")

        for failed in (False, True):
            with self.subTest(failed=failed):
                output = {"agent": "codex", "action": "check", "results": [
                    {"plugin": "one@fixture", "status": "installed"}]}
                stdout = io.StringIO()
                failure = InstallError("FIXTURE", "Safe refusal") if failed else None
                with patch.object(installer, "run", return_value=output, side_effect=failure), \
                        redirect_stdout(stdout), redirect_stderr(UnavailableStderr()):
                    code = installer.main(["--check", "one@fixture"])
                parsed = json.loads(stdout.getvalue())
                self.assertEqual(code, 1 if failed else 0)
                if failed:
                    self.assertEqual(parsed["code"], "FIXTURE")
                else:
                    self.assertEqual(parsed, output)


if __name__ == "__main__":
    unittest.main()
