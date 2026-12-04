"""CLI exit status distinguishes observation from incomplete execution."""

from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import workflow_local


class CliTests(unittest.TestCase):
    def test_recovery_uses_existing_project_without_starting_supervisor(self):
        with (
            patch.dict(os.environ, {"LOCAL_WORKFLOW_CHILD": "0"}),
            patch.object(
                workflow_local.project,
                "discover",
                return_value=Path("/private/project"),
            ),
            patch.object(
                workflow_local.recovery, "apply", return_value={"status": "recovered"}
            ) as apply,
            patch.object(workflow_local.supervisor, "ensure") as ensure,
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(
                workflow_local.main(
                    [
                        "amend-recover",
                        "--project-root",
                        "/private/source",
                        "--request",
                        "/private/request.json",
                    ]
                ),
                0,
            )
        apply.assert_called_once_with(
            Path("/private/project"), Path("/private/request.json")
        )
        ensure.assert_not_called()
        self.assertEqual(json.loads(output.getvalue())["status"], "recovered")

    def test_worker_cannot_amend_scope(self):
        with (
            patch.dict(os.environ, {"LOCAL_WORKFLOW_CHILD": "1"}),
            patch.object(workflow_local.recovery, "apply") as apply,
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(
                workflow_local.main(
                    [
                        "amend-recover",
                        "--project-root",
                        "/private/source",
                        "--request",
                        "/private/request.json",
                    ]
                ),
                2,
            )
        apply.assert_not_called()

    def invoke(self, command, result):
        controller = Mock()
        controller.config = {
            "release": {"root": str(Path(workflow_local.__file__).parents[2])}
        }
        controller.execute.return_value = result
        controller.status.return_value = result
        controller.deliver.return_value = result
        argv = [command]
        if command != "status":
            argv += ["--run-dir", "/unused-owned-run"]
        output = io.StringIO()
        with (
            patch.object(workflow_local.runner, "Controller", return_value=controller),
            patch.object(workflow_local.runner, "verify_release"),
            patch.object(
                workflow_local.runner,
                "discover",
                return_value=Path("/unused-owned-run"),
            ),
            redirect_stdout(output),
        ):
            code = workflow_local.main(argv)
        self.assertEqual(json.loads(output.getvalue()), result)
        return code

    def test_start_reports_supervisor_failure_after_admission(self):
        with (
            patch.object(workflow_local.runner, "read_json", return_value={}),
            patch.object(
                workflow_local.project,
                "admit",
                return_value={"status": "created", "project_dir": "/private/project"},
            ),
            patch.object(
                workflow_local.supervisor,
                "ensure",
                return_value={"status": "unknown", "reason": "launch_unconfirmed"},
            ),
            redirect_stdout(io.StringIO()) as output,
        ):
            code = workflow_local.main(
                [
                    "start",
                    "--project-root",
                    "/private/source",
                    "--host",
                    "codex",
                    "--profile",
                    "implement",
                    "--backlog",
                    "/private/backlog.json",
                ]
            )
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(output.getvalue())["status"], "created")

    def test_cancel_ensures_cleanup_owner_after_prior_supervisor_exited(self):
        owner = Mock()
        owner.config = {"profile": "implement"}
        owner.control.return_value = {"state": "cancelling"}
        with (
            patch.object(
                workflow_local.project,
                "discover",
                return_value=Path("/private/project"),
            ),
            patch.object(workflow_local.project, "Project", return_value=owner),
            patch.object(
                workflow_local.supervisor, "ensure", return_value={"status": "running"}
            ) as ensure,
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(
                workflow_local.main(
                    ["cancel", "--project-root", "/private/source", "--host", "codex"]
                ),
                0,
            )
        owner.control.assert_called_once_with("cancel")
        ensure.assert_called_once_with(Path("/private/project"), "codex")

    def test_blocked_projection_is_failed_execution(self):
        self.assertEqual(
            self.invoke("execute", {"state": "blocked", "counts": {"blocked": 1}}), 2
        )

    def test_blocked_projection_remains_successful_read_only_status(self):
        self.assertEqual(self.invoke("status", {"state": "blocked"}), 0)

    def test_delivery_outcome_controls_exit_status(self):
        self.assertEqual(self.invoke("deliver", {"status": "conflict"}), 2)
        self.assertEqual(self.invoke("deliver", {"status": "changes_requested"}), 2)
        self.assertEqual(self.invoke("deliver", {"status": "delivered"}), 0)


if __name__ == "__main__":
    unittest.main()
