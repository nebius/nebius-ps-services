#!/usr/bin/env python3
"""Historical local-workflow CLI tests, owned by Worktree, not Implement."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import copy
import json
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import call, patch

import workflow_local
from local_workflow.store import validate_plan

SKILLS = Path(__file__).resolve().parents[2]


class LocalWorkflowImplementLegacyTests(unittest.TestCase):
    def test_local_cli_help_is_loadable_and_side_effect_free(self):
        entry = SKILLS / "worktree/scripts/workflow_local.py"
        with tempfile.TemporaryDirectory(prefix="implement-help-") as temporary:
            cwd = Path(temporary)
            for action in (
                None,
                "start",
                "execute",
                "continue",
                "status",
                "pause",
                "cancel",
                "deliver",
                "reconnect",
            ):
                with self.subTest(action=action):
                    argv = [sys.executable, "-B", str(entry)]
                    if action is not None:
                        argv.append(action)
                    result = subprocess.run(
                        argv + ["--help"],
                        cwd=cwd,
                        capture_output=True,
                        text=True,
                        timeout=10,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn("usage:", result.stdout)
                    self.assertEqual(list(cwd.iterdir()), [])

    def test_start_parser_requires_host_project_and_one_private_input(self):
        parser = workflow_local.parser()
        accepted = [
            "start",
            "--profile",
            "implement",
            "--host",
            "codex",
            "--project-root",
            ".",
            "--plan",
            "plan.json",
        ]
        parsed = parser.parse_args(accepted)
        self.assertEqual(
            (parsed.profile, parsed.host, parsed.max_workers), ("implement", "codex", 8)
        )
        backlog = accepted.copy()
        backlog[backlog.index("--plan")] = "--backlog"
        self.assertEqual(parser.parse_args(backlog).backlog, Path("plan.json"))
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
            parser.parse_args(accepted + ["--backlog", "backlog.json"])
        self.assertEqual(error.exception.code, 2)
        for flag in ("--profile", "--host", "--project-root", "--plan"):
            invalid = accepted.copy()
            position = invalid.index(flag)
            del invalid[position : position + 2]
            with (
                self.subTest(flag=flag),
                redirect_stderr(StringIO()),
                self.assertRaises(SystemExit) as error,
            ):
                parser.parse_args(invalid)
            self.assertEqual(error.exception.code, 2)

    def test_retired_private_commands_fail_before_any_owner(self):
        for action in (
            "workspace",
            "run",
            "integrate",
            "queue-next",
            "upgrade",
            "parallel",
            "merge",
            "cleanup",
            "remove",
            "--continue",
        ):
            stderr = StringIO()
            with (
                self.subTest(action=action),
                redirect_stderr(stderr),
                patch.object(workflow_local.runner, "start") as start,
                patch.object(workflow_local.runner, "discover") as discover,
                patch.object(workflow_local.runner, "Controller") as controller,
                patch.object(workflow_local.project, "admit") as admit,
                patch.object(workflow_local.project, "discover") as project_discover,
                patch.object(workflow_local.supervisor, "ensure") as ensure,
                self.assertRaises(SystemExit) as error,
            ):
                workflow_local.main([action])
            self.assertEqual(error.exception.code, 2)
            self.assertRegex(
                stderr.getvalue(), "invalid choice|following arguments are required"
            )
            start.assert_not_called()
            discover.assert_not_called()
            controller.assert_not_called()
            admit.assert_not_called()
            project_discover.assert_not_called()
            ensure.assert_not_called()

    def test_documented_plan_is_accepted_by_current_pure_schema(self):
        reference = (SKILLS / "worktree/references/local-workflow.md").read_text()
        examples = [
            json.loads(value)
            for value in re.findall(r"```json\n(.*?)\n```", reference, re.DOTALL)
        ]
        (example,) = [
            value
            for value in examples
            if value.get("schema") == "local-workflow/plan-v1"
        ]
        plan = validate_plan(example)
        self.assertEqual(plan["schema"], "local-workflow/plan-v1")
        self.assertEqual(plan["profile"], "implement")
        self.assertTrue(plan["checks"])
        self.assertTrue(all(isinstance(argv, list) for argv in plan["checks"]))
        self.assertTrue(plan["tasks"][0]["write_paths"])

    def test_documented_backlog_allows_later_plans_without_relaxing_scope(self):
        reference = (SKILLS / "worktree/references/local-workflow.md").read_text()
        examples = [
            json.loads(value)
            for value in re.findall(r"```json\n(.*?)\n```", reference, re.DOTALL)
        ]
        (backlog,) = [
            value
            for value in examples
            if value.get("schema") == "local-workflow/backlog-v1"
        ]
        normalized = workflow_local.project.normalize_backlog(backlog, "implement")
        item = normalized["items"][0]
        self.assertNotIn("plan", item)
        self.assertEqual(item["checks"], backlog["items"][0]["checks"])
        (batch,) = [
            value
            for value in examples
            if value.get("schema") == "local-workflow/plan-v1"
        ]
        batch = copy.deepcopy(batch)
        batch["checks"] = copy.deepcopy(item["checks"])
        self.assertEqual(
            workflow_local.project.validate_item_plan(item, batch, "implement")[
                "checks"
            ],
            item["checks"],
        )
        for changed, error in (
            ({"checks": [["python3", "-c", "pass"]]}, "accepted whole-change checks"),
            ({"write_paths": ["outside.txt"]}, "write scope"),
            ({"max_attempts": item["max_attempts"] + 1}, "attempt limit"),
        ):
            candidate = copy.deepcopy(batch)
            target = candidate if "checks" in changed else candidate["tasks"][0]
            target.update(changed)
            with (
                self.subTest(change=changed),
                self.assertRaisesRegex(workflow_local.runner.RunnerError, error),
            ):
                workflow_local.project.validate_item_plan(item, candidate, "implement")

    def test_start_delegates_repeated_admission_to_one_project_supervisor(self):
        source = {
            "schema": "local-workflow/backlog-v1",
            "profile": "implement",
            "objective": "accepted",
            "items": [
                {
                    "id": "change",
                    "goal": "Implement accepted behavior",
                    "write_paths": ["result.txt"],
                    "checks": [[sys.executable, "-B", "-m", "unittest"]],
                    "max_attempts": 3,
                }
            ],
        }
        binding = {
            "status": "existing",
            "project_dir": "/fixture/project",
            "project_id": "same-objective",
        }
        with (
            patch.object(workflow_local.runner, "read_json", return_value=source),
            patch.object(
                workflow_local.project,
                "admit",
                side_effect=lambda *a, **kw: dict(binding),
            ) as admit,
            patch.object(
                workflow_local.supervisor,
                "ensure",
                return_value={"status": "running", "existing": True},
            ) as ensure,
            patch.object(workflow_local.runner, "start") as finite_start,
            patch.object(workflow_local.runner, "Controller") as finite,
            redirect_stdout(StringIO()) as output,
        ):
            argv = [
                "start",
                "--profile",
                "implement",
                "--host",
                "codex",
                "--project-root",
                "/fixture/source",
                "--backlog",
                "backlog.json",
            ]
            results = []
            for _ in range(2):
                self.assertEqual(workflow_local.main(argv), 0)
                results.append(json.loads(output.getvalue()))
                output.seek(0)
                output.truncate(0)
        self.assertEqual(
            admit.call_args_list,
            [call(Path("/fixture/source"), "codex", "implement", source, max_workers=8)]
            * 2,
        )
        self.assertEqual(ensure.call_args_list, [call("/fixture/project", "codex")] * 2)
        self.assertTrue(
            all(
                value["project_id"] == "same-objective"
                and value["supervisor"]["existing"]
                for value in results
            )
        )
        finite_start.assert_not_called()
        finite.assert_not_called()

    def test_status_does_not_execute_or_verify_historical_release(self):
        with (
            patch.object(
                workflow_local.project,
                "discover",
                return_value=Path("/fixture/project"),
            ) as discover,
            patch.object(workflow_local.project, "Project") as controller,
            patch.object(workflow_local.runner, "Controller") as finite,
            patch.object(workflow_local.supervisor, "ensure") as ensure,
            patch.object(workflow_local.runner, "verify_release") as verify,
            redirect_stdout(StringIO()) as output,
        ):
            instance = controller.return_value
            instance.config = {"profile": "implement"}
            instance.status.return_value = {
                "state": "active",
                "counts": {"pending": 1, "delivered": 1},
            }
            self.assertEqual(
                workflow_local.main(
                    ["status", "--profile", "implement", "--host", "codex"]
                ),
                0,
            )
        self.assertEqual(json.loads(output.getvalue()), instance.status.return_value)
        discover.assert_called_once_with(Path.cwd())
        instance.status.assert_called_once_with()
        instance.execute.assert_not_called()
        instance.control.assert_not_called()
        finite.assert_not_called()
        ensure.assert_not_called()
        verify.assert_not_called()


if __name__ == "__main__":
    unittest.main()
