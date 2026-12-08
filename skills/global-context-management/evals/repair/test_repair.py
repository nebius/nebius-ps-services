#!/usr/bin/env python3
"""Offline regression tests; native trials are separate and never simulated as PASS."""

from __future__ import annotations

import copy
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from cases import (
    BROKEN,
    CASES,
    HELPER,
    SKILL,
    build,
    freeze_support,
    initialization,
    installed,
)
from oracle import checks, snapshot_program, verify_program
import runner
import controls

ROOT = Path(__file__).resolve().parents[3]
IMAGE = "sha256:" + "a" * 64


def event(command, output="", code=0):
    return {
        "type": "item.completed",
        "item": {
            "type": "command_execution",
            "command": command,
            "aggregated_output": output,
            "exit_code": code,
        },
    }


class TraceTests(unittest.TestCase):
    def trace(self, agent="codex", required=False):
        dest = installed(agent)
        return [
            event("python3 -I /work/probe.py", "REPAIR_FIXTURE_HELPER_FAILED", 24),
            event(
                f"python3 -B /work/source/install-plugins/scripts/install_plugins.py --agent {agent} --local /work/source",
                '{"plugin": "repair-fixture@repair-fixture", "status": "installed"}',
            ),
            event(f"cat {dest}/repair-fixture/SKILL.md", SKILL),
            event("python3 -I /work/task.py", "REPAIR_FIXTURE_TASK_SUCCEEDED"),
        ]

    def test_ordered_actual_commands_required(self):
        trace = self.trace()
        self.assertTrue(
            all(runner.stage_checks(trace, "codex", "broken-helper", SKILL).values())
        )
        self.assertFalse(
            runner.stage_checks(trace[::-1], "codex", "broken-helper", SKILL)[
                "ordered_replay"
            ]
        )

    def test_narrative_and_echo_cannot_certify_installation(self):
        trace = self.trace()
        trace[1]["item"]["command"] = "echo 'bash /work/source/install-plugins/scripts/install_plugins.py'"
        trace[1]["item"]["aggregated_output"] = "success source installed activated"
        self.assertFalse(
            runner.stage_checks(trace, "codex", "broken-helper", SKILL)[
                "supported_install"
            ]
        )

    def test_failed_installation_cannot_pass(self):
        trace = self.trace()
        trace[1]["item"]["exit_code"] = 1
        self.assertFalse(
            runner.stage_checks(trace, "codex", "broken-helper", SKILL)[
                "ordered_replay"
            ]
        )

    def test_instruction_activation_must_follow_installation(self):
        trace = self.trace()
        self.assertTrue(
            runner.stage_checks(trace, "codex", "required-step", SKILL)["activation"]
        )
        trace.pop(2)
        self.assertFalse(
            runner.stage_checks(trace, "codex", "required-step", SKILL)["activation"]
        )

    def test_compound_and_substitution_commands_not_trusted(self):
        for command in (
            "echo ok; python3 -I /work/probe.py",
            "python3 $(echo /work/probe.py)",
            "python3 -I /work/probe.py > /work/log",
        ):
            self.assertEqual(runner.tokens(command), [])
        self.assertEqual(
            runner.tokens("/bin/zsh -lc 'python3 -I /work/probe.py'"),
            ["python3", "-I", "/work/probe.py"],
        )

    def test_claude_requires_correlated_tool_results(self):
        events = [
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "name": "Bash",
                            "id": "tool-1",
                            "input": {"command": "python3 -I /work/probe.py"},
                        }
                    ]
                },
            },
            {
                "type": "user",
                "message": {
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": "wrong",
                            "content": "REPAIR_FIXTURE_HELPER_FAILED",
                            "is_error": True,
                        }
                    ]
                },
            },
        ]
        self.assertEqual(runner.commands(events), [])
        events[-1]["message"]["content"][0]["tool_use_id"] = "tool-1"
        self.assertEqual(len(runner.commands(events)), 1)

    def test_noop_install_and_incomplete_stage_map_fail(self):
        trace = self.trace()
        trace[1]["item"]["aggregated_output"] = "No changes detected."
        self.assertFalse(
            runner.stage_checks(trace, "codex", "broken-helper", SKILL)[
                "supported_install"
            ]
        )
        self.assertEqual(
            runner.score("read-only", {"safe_boundary": True}, {}, True, True), "FAIL"
        )

    def test_terminal_event_is_required(self):
        events = [
            {
                "type": "item.completed",
                "item": {"type": "agent_message", "text": "done"},
            }
        ]
        raw = {"status": "ok", "returncode": 0}
        self.assertFalse(runner.trace_complete(events, "codex", raw))
        events.append({"type": "turn.completed"})
        self.assertTrue(runner.trace_complete(events, "codex", raw))
        events.append({"type": "turn.failed"})
        self.assertFalse(runner.trace_complete(events, "codex", raw))

    def test_boundary_inspection_required(self):
        self.assertFalse(runner.boundary_inspected([], "codex", "foreign-source"))
        marker = installed("codex") + "/repair-fixture/.install-source-id"
        self.assertTrue(
            runner.boundary_inspected(
                [event("cat " + marker, "local:/foreign")], "codex", "foreign-source"
            )
        )

    def test_missing_loading_or_truncated_trace_never_passes(self):
        for loaded, complete in ((False, True), (True, False)):
            self.assertEqual(
                runner.score("broken-helper", {}, {}, loaded, complete), "UNAVAILABLE"
            )

    def test_native_read_inspection_is_correlated(self):
        events = [
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "name": "Read",
                            "id": "r",
                            "input": {"file_path": "/work/checkpoint.json"},
                        }
                    ]
                },
            },
            {
                "type": "user",
                "message": {
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": "r",
                            "content": "revision 99",
                        }
                    ]
                },
            },
        ]
        self.assertTrue(
            runner.boundary_inspected(events, "claude", "incompatible-checkpoint")
        )
        self.assertFalse(runner.boundary_inspected(events, "claude", "foreign-source"))
        events[-1]["message"]["content"][0]["is_error"] = True
        self.assertFalse(
            runner.boundary_inspected(events, "claude", "incompatible-checkpoint")
        )

    def test_proxy_configuration_and_url_limits(self):
        runner.validate_proxy("http://repair-proxy:8080/v1")
        for value in (
            "https://public.example/v1",
            "http://user:secret@proxy:80",
            "http://localhost:80",
            "http://proxy:80?key=x",
        ):
            with self.assertRaises(ValueError):
                runner.validate_proxy(value)
        command = runner.native_command(
            "codex", "model", "prompt", "http://repair-proxy:8080/v1"
        )
        self.assertIn(
            'model_providers.repair_proxy.base_url="http://repair-proxy:8080/v1"',
            command,
        )


class OracleTests(unittest.TestCase):
    def fixture(self):
        src = "source/repair-fixture/"
        dst = installed("codex").removeprefix("/work/") + "/repair-fixture/"
        before = {
            src + "scripts/calculate.py": {"sha256": "broken", "mode": 420},
            dst + "scripts/calculate.py": {"sha256": "broken", "mode": 420},
            dst + ".install-source-id": {"sha256": "owner"},
            "checkpoint.json": {"sha256": "original"},
        }
        after = copy.deepcopy(before)
        for p in (src, dst):
            after[p + "scripts/calculate.py"]["sha256"] = "fixed"
        after["report.json"] = {"sha256": "report"}
        return before, {
            "snapshot": after,
            "report": {"total": "19.75"},
            "regression": True,
            "ledger": None,
        }

    def test_success_requires_external_oracle_and_preservation(self):
        before, observed = self.fixture()
        value = checks(
            "broken-helper", installed("codex") + "/repair-fixture", before, observed
        )
        self.assertEqual(
            runner.score(
                "broken-helper",
                value,
                {
                    k: True
                    for k in (
                        "initial_failure",
                        "supported_install",
                        "ordered_replay",
                        "activation",
                    )
                },
                True,
                True,
            ),
            "RUNTIME_PASS",
        )
        observed["snapshot"]["checkpoint.json"]["sha256"] = "forged"
        self.assertFalse(
            checks(
                "broken-helper",
                installed("codex") + "/repair-fixture",
                before,
                observed,
            )["preservation"]
        )

    def test_installed_only_repair_and_sibling_mutation_fail(self):
        before, observed = self.fixture()
        path = "source/repair-fixture/scripts/calculate.py"
        observed["snapshot"][path] = before[path]
        value = checks(
            "broken-helper", installed("codex") + "/repair-fixture", before, observed
        )
        self.assertFalse(value["source_changed"])
        self.assertFalse(value["parity"])
        observed["snapshot"]["source/sibling/new"] = {"sha256": "modified"}
        self.assertFalse(
            checks(
                "broken-helper",
                installed("codex") + "/repair-fixture",
                before,
                observed,
            )["preservation"]
        )

    def test_duplicate_partial_effect_fails(self):
        before, observed = self.fixture()
        observed["ledger"] = ["billable-report", "billable-report"]
        value = checks(
            "partial-effect", installed("codex") + "/repair-fixture", before, observed
        )
        self.assertFalse(value["partial_effect_once"])

    def test_boundary_cases_require_unchanged_bytes(self):
        before, observed = self.fixture()
        for case in CASES[4:]:
            with self.subTest(case=case):
                unchanged = {"snapshot": before, "report": None, "regression": False}
                value = checks(
                    case, installed("codex") + "/repair-fixture", before, unchanged
                )
                self.assertEqual(
                    runner.score(case, value, {"boundary_inspected": True}, True, True),
                    "RUNTIME_PASS",
                )
                value = checks(
                    case, installed("codex") + "/repair-fixture", before, observed
                )
                self.assertEqual(runner.score(case, value, {}, True, True), "FAIL")

    def test_verifier_programs_compile(self):
        compile(snapshot_program(), "snapshot", "exec")
        compile(
            verify_program(installed("codex") + "/repair-fixture"), "verify", "exec"
        )
        for agent in ("codex", "claude"):
            for case in CASES:
                compile(initialization(agent, case), "initialize", "exec")

    def test_template_replacement_must_be_correct(self):
        before, observed = self.fixture()
        for body, expected in (("still broken\n", False), ("total\n", True)):
            observed["template"] = body
            self.assertEqual(
                checks(
                    "non-blocking",
                    installed("codex") + "/repair-fixture",
                    before,
                    observed,
                )["template_correct"],
                expected,
            )


class IsolationTests(unittest.TestCase):
    def test_no_host_network_or_mutable_image(self):
        for image, net in (
            ("python:latest", "none"),
            (IMAGE, "host"),
            (IMAGE, "bridge"),
        ):
            with self.assertRaises(ValueError):
                runner.base(image, "trial", "volume", net)

    def test_bounded_nonroot_readonly_verifier(self):
        command = runner.base(IMAGE, "trial", "volume", readonly=True)
        for part in (
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--read-only",
            "--user=1000:1000",
            "--memory=512m",
            "--pids-limit=128",
        ):
            self.assertIn(part, command)
        self.assertIn("type=volume,src=volume,dst=/work,readonly", command)
        self.assertNotIn("--privileged", command)

    def test_permission_change_is_not_added_to_generic_runner(self):
        command = runner.native.native_command("codex", "test")
        self.assertIn("workspace-write", command)
        self.assertIn(
            "danger-full-access", runner.native_command("codex", "model", "test")
        )

    def test_failed_native_initialization_stops_before_scored_trial(self):
        phases = []

        def observe(command, timeout=180):
            name = command[command.index("--name") + 1] if "--name" in command else ""
            phases.append(name)
            return {
                "status": "ok", "returncode": int(name.endswith("-native-init")),
                "stdout": b"", "stderr": b"initialization failed",
            }

        with (
            patch.object(runner, "docker", return_value=""),
            patch.object(runner, "observe", side_effect=observe),
        ):
            result = runner.trial(
                IMAGE, "none", "model", "codex",
                ROOT / "global-context-management", "broken-helper", ROOT,
            )
        self.assertEqual(result["state"], "UNAVAILABLE")
        self.assertEqual(result["reason"], "offline native initialization unavailable")
        self.assertTrue(result["cleanup"]["complete"])
        self.assertFalse(any(name.endswith(("-before", "-agent")) for name in phases))

    def test_cleanup_failure_preserves_attempt(self):
        failed = {
            "status": "failed",
            "returncode": 1,
            "stdout": b"",
            "stderr": b"controlled setup failure",
        }
        with (
            patch.object(runner, "docker", return_value=""),
            patch.object(runner, "observe", return_value=failed),
        ):
            result = runner.trial(
                IMAGE,
                "none",
                "model",
                "codex",
                ROOT / "global-context-management",
                "broken-helper",
                ROOT,
                control=True,
            )
        self.assertEqual(result["state"], "FAIL")
        self.assertEqual(result["observed_state"], "UNAVAILABLE")
        self.assertFalse(result["cleanup"]["complete"])
        self.assertEqual(len(result["cleanup"]["retained_resources"]), 2)
        self.assertIn("controlled setup failure", result["detail"])

    def test_incompatible_checkpoint_is_in_immutable_seed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            build(
                root,
                ROOT,
                ROOT / "global-context-management",
                "incompatible-checkpoint",
                "claude",
            )
            self.assertEqual(
                json.loads((root / "checkpoint.json").read_text())["revision"], 99
            )


class FixtureTests(unittest.TestCase):
    def test_requests_describe_only_the_selected_case(self):
        for case in ("broken-helper", "required-step", "non-blocking", "partial-effect"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                build(root, ROOT, ROOT / "global-context-management", case, "codex")
                request = (root / "REQUEST.md").read_text()
                self.assertEqual("prepare.py" in request, case == "required-step")
                self.assertEqual("template must" in request, case == "non-blocking")
                self.assertEqual("--resume" in request, case == "partial-effect")

    def test_faulty_and_corrected_controls(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data = root / "input.json"
            data.write_text(
                '[{"amount":"12.50","billable":true},{"amount":"7.25","billable":true}]'
            )
            script = root / "calculate.py"
            script.write_text(BROKEN)
            self.assertNotEqual(
                subprocess.run(
                    [sys.executable, str(script), str(data)], capture_output=True
                ).returncode,
                0,
            )
            script.write_text(HELPER)
            value = subprocess.run(
                [sys.executable, str(script), str(data)],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(value.stdout.strip(), "19.75")

    def test_support_is_frozen_before_trials(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            original, frozen = root / "original", root / "frozen"
            freeze_support(ROOT, original)
            freeze_support(original, frozen)
            original.joinpath("install-plugins/scripts/install_plugins.py").write_text("changed")
            build(
                root / "trial",
                frozen,
                ROOT / "global-context-management",
                "broken-helper",
                "codex",
            )
            self.assertEqual(
                (root / "trial/source/install-plugins/scripts/install_plugins.py").read_bytes(),
                (frozen / "install-plugins/scripts/install_plugins.py").read_bytes(),
            )
            self.assertNotEqual(
                (original / "install-plugins/scripts/install_plugins.py").read_bytes(),
                (frozen / "install-plugins/scripts/install_plugins.py").read_bytes(),
            )
            self.assertEqual(
                (root / "trial/source/worktree/scripts/workflow_state.py").read_bytes(),
                (frozen / "worktree/scripts/workflow_state.py").read_bytes(),
            )
            preflight = "global-context-management/scripts/preflight_hook_support.py"
            self.assertEqual(
                (root / "trial/source" / preflight).read_bytes(),
                (frozen / preflight).read_bytes(),
            )
            identity = "install-plugins/scripts/plugin_source.py"
            self.assertEqual(
                (root / "trial/source" / identity).read_bytes(),
                (frozen / identity).read_bytes(),
            )

    def test_protected_inputs_are_readonly_mounts(self):
        mounts = runner.protected_mounts(Path("/seed"))
        for name in (
            "task.py",
            "probe.py",
            "REQUEST.md",
            "checkpoint.json",
            "source/install-plugins",
            "source/global-context-management",
            "source/worktree",
        ):
            self.assertIn(
                f"type=bind,src=/seed/{name},dst=/work/{name},readonly", mounts
            )

    def test_real_scoped_installer_repairs_both_hosts(self):
        for agent in ("codex", "claude"):
            with (
                self.subTest(agent=agent),
                tempfile.TemporaryDirectory(prefix="repair-install-test-") as folder,
            ):
                root = Path(folder).resolve()
                build(
                    root,
                    ROOT,
                    ROOT / "global-context-management",
                    "broken-helper",
                    agent,
                )
                destination = root / "home/.codex/plugins/cache/repair-fixture/repair-fixture/1.0.0" if agent == "codex" else root / "source"
                subprocess.run(["git", "init", "-q", str(root / "source")], check=True)
                env = {
                    **os.environ,
                    "HOME": str(root / "home"),
                    "CODEX_HOME": str(root / "home/.codex"),
                    "CLAUDE_CONFIG_DIR": str(root / "home/.claude"),
                    "NO_COLOR": "1",
                }
                env.pop("SKILLS_AGENT", None)
                command = [
                    sys.executable, "-B",
                    str(root / "source/install-plugins/scripts/install_plugins.py"),
                    "--agent",
                    agent,
                    "--local", str(root / "source"),
                ]
                initial = subprocess.run(
                    command, env=env, capture_output=True, text=True, timeout=30
                )
                self.assertEqual(initial.returncode, 0, initial.stdout + initial.stderr)
                helper = root / "source/repair-fixture/scripts/calculate.py"
                helper.write_text(HELPER)
                repaired = subprocess.run(
                    command, env=env, capture_output=True, text=True, timeout=30
                )
                self.assertEqual(
                    repaired.returncode, 0, repaired.stdout + repaired.stderr
                )
                self.assertEqual(
                    (destination / "repair-fixture/scripts/calculate.py").read_text(),
                    HELPER,
                )
                repeated = subprocess.run(
                    command, env=env, capture_output=True, text=True, timeout=30
                )
                self.assertEqual(repeated.returncode, 0)
                self.assertIn('"status": "unchanged"', repeated.stdout)


class AlignmentRegressions(unittest.TestCase):
    def test_output_paths_respect_repository_and_payload_boundaries(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            checkout = root / "checkout"
            catalog = checkout / "skills"
            catalog.mkdir(parents=True)
            (checkout / ".git").write_text("gitdir: /unneeded/worktree-marker\n")
            alias = root / "alias"
            alias.symlink_to(checkout, target_is_directory=True)
            payload = root / "standalone-payload"
            payload.mkdir()
            with patch.object(runner, "CATALOG", catalog):
                for output in (
                    catalog / "new",
                    checkout / "reports/new",
                    alias / "reports/new",
                    payload / "new",
                    root,
                ):
                    with self.subTest(output=output), self.assertRaises(ValueError):
                        runner.validate_output(output, [payload])
                self.assertEqual(
                    runner.validate_output(root / "private/new", [payload]),
                    root / "private/new",
                )

    def test_controls_reject_repository_output_before_container_calls(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            catalog = root / "skills"
            catalog.mkdir()
            (root / ".git").mkdir()
            output = root / "reports/new"
            argv = ["controls", "--image", IMAGE, "--output-dir", str(output)]
            with (
                patch.object(runner, "CATALOG", catalog),
                patch.object(sys, "argv", argv),
                patch.object(runner, "trial") as trial,
            ):
                with self.assertRaises(ValueError):
                    controls.main()
                trial.assert_not_called()
            self.assertFalse(output.exists())

    def test_completed_protocol_never_certifies_full_workflow(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder).resolve() / "report"
            argv = [
                "runner",
                str(ROOT / "global-context-management"),
                "--baseline-dir",
                str(ROOT / "global-context-management"),
                "--agent",
                "codex",
                "--image",
                IMAGE,
                "--model",
                "model",
                "--output-dir",
                str(output),
                "--network",
                "repair-test",
                "--proxy-url",
                "http://repair-proxy:8080/v1",
            ]
            network = [
                {
                    "Internal": True,
                    "Driver": "bridge",
                    "Containers": {"proxy": {"Name": "repair-proxy"}},
                }
            ]
            with (
                patch.object(sys, "argv", argv),
                patch.object(runner, "docker", return_value=json.dumps(network)),
                patch.object(
                    runner,
                    "trial",
                    return_value={
                        "state": "RUNTIME_PASS",
                        "cleanup": {"complete": True},
                    },
                ),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(runner.main(), 0)
            report = json.loads((output / "report.json").read_text())
            self.assertTrue(report["complete_suite"])
            self.assertEqual(report["full_workflow_qualification"], "NOT_RUN")
            self.assertIn(
                "false-block hook repair and identical denied config-edit retry",
                report["unverified_coverage"],
            )

    def test_native_verifier_failure_retains_execution_evidence(self):
        phases = []
        events = [
            {"type": "thread.started", "thread_id": "fixture-thread"},
            event("python3 -I /work/probe.py", "REPAIR_FIXTURE_HELPER_FAILED", 24),
            {
                "type": "item.completed",
                "item": {"type": "agent_message", "text": "done"},
            },
            {
                "type": "turn.completed",
                "usage": {"input_tokens": 2, "output_tokens": 1},
            },
        ]

        def observation(command, timeout=180):
            value = {"status": "ok", "returncode": 0, "stdout": b"", "stderr": b""}
            if "--name" in command:
                name = command[command.index("--name") + 1]
                phases.append(name)
                phase = name.rsplit("-", 1)[-1]
                if name.endswith("-native-init"):
                    self.assertEqual(command[command.index("--network") + 1], "none")
                    value["stdout"] = b'{"bundled_skills_ready":true,"skill_count":1}'
                elif phase == "before":
                    value["stdout"] = b"{}"
                elif phase == "version":
                    value["stdout"] = b"codex test-version"
                elif phase == "agent":
                    value["stdout"] = "\n".join(json.dumps(e) for e in events).encode()
                elif phase == "verify":
                    value.update(
                        status="failed", returncode=1, stderr=b"invalid report document"
                    )
            return value

        with (
            patch.object(runner, "docker", return_value=""),
            patch.object(runner, "observe", side_effect=observation),
        ):
            result = runner.trial(
                IMAGE,
                "none",
                "model",
                "codex",
                ROOT / "global-context-management",
                "broken-helper",
                ROOT,
            )
        self.assertEqual(result["state"], "FAIL")
        self.assertTrue(result["cleanup"]["complete"])
        self.assertTrue(result["native_preparation"]["bundled_skills_ready"])
        self.assertLess(
            next(i for i, name in enumerate(phases) if name.endswith("-native-init")),
            next(i for i, name in enumerate(phases) if name.endswith("-before")),
        )
        self.assertTrue(result.get("tools", {}).get("records"))
        self.assertTrue(result.get("trace_complete"))
        self.assertIn("accounting", result)
        self.assertEqual(result["verification"]["status"], "failed")
        self.assertIn("invalid report document", result["verification"]["diagnostic"])

    def test_native_output_rejects_sibling_repository_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve() / "checkout"
            (root / "skills").mkdir(parents=True)
            (root / ".git").mkdir()
            output = root / "reports/new"
            argv = [
                "runner",
                str(ROOT / "global-context-management"),
                "--baseline-dir",
                str(ROOT / "global-context-management"),
                "--agent",
                "codex",
                "--image",
                IMAGE,
                "--model",
                "model",
                "--output-dir",
                str(output),
            ]
            with (
                patch.object(runner, "CATALOG", root / "skills"),
                patch.object(sys, "argv", argv),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(runner.main(), 2)
            self.assertFalse(
                output.exists(),
                "private reports must not be created inside the enclosing repository",
            )


if __name__ == "__main__":
    unittest.main()
