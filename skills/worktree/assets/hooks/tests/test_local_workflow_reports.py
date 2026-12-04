"""Read-only native session reports; no automatic dispatcher reconnection."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import copy
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock

HOOKS = Path(__file__).resolve().parents[1]
SOURCE = HOOKS / "session_start_local_workflow.py"
SPEC = importlib.util.spec_from_file_location("session_report_test", SOURCE)
HOOK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(HOOK)


class ReportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="session-report-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.root.chmod(0o700)
        self.home, self.state, self.project = [
            self.root / name for name in ("home", "state", "project")
        ]
        for path in (self.home, self.state, self.project):
            path.mkdir(mode=0o700)
        self.env = mock.patch.dict(
            os.environ,
            {
                "LOCAL_WORKFLOW_STATE_HOME": str(self.state),
                "LOCAL_WORKFLOW_CHILD": "0",
                "CODEX_HOME": str(self.home),
                "CLAUDE_CONFIG_DIR": str(self.home),
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        support = HOOK._load_skill_support(
            "runtime", SOURCE, "worktree/assets/hooks/session_start_local_workflow.py"
        )
        self.runtime = support["agent_runtime"]
        self.host = mock.patch.object(self.runtime, "agent_name", return_value="codex")
        self.host.start()
        self.addCleanup(self.host.stop)
        self.clock = mock.patch.object(HOOK.time, "time", return_value=1000.0)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.payload = {
            "hook_event_name": "SessionStart",
            "cwd": str(self.project),
            "session_id": "native-session-one",
        }
        key = hashlib.sha256(os.fsencode(str(self.project))).hexdigest()
        self.pointer = self.state / "projects" / key / "current.json"
        self.directory = self.pointer.parent / "objectives" / ("a" * 64)
        self.write(self.pointer, {"objective_id": "a" * 64})
        self.write(
            self.directory / "project.json",
            {
                "schema": "local-workflow/project-v1",
                "project_id": "a" * 64,
                "project_root": str(self.project),
                "host": "codex",
                "profile": "implement",
            },
        )
        self.value = {
            "schema": "local-workflow/watcher-v1",
            "status": "watching",
            "project_state": "blocked",
            "observed_at": 1000.0,
            "report": {
                "issues": [
                    {
                        "id": "b" * 64,
                        "category": "blocked",
                        "next_action": "ignored input action",
                        "item_id": "SLICE-006",
                        "task_id": "TASK-003",
                    }
                ],
                "issue_count": 1,
                "dependencies": [],
                "observed_at": 1000.0,
                "coverage": {"atomic_across_runs": False, "runs": [], "complete": True},
            },
        }
        self.write(self.directory / "watcher.json", self.value)
        self.write(
            self.directory / "state.sqlite", {"not_a_database": "must never be opened"}
        )
        self.before = self.product_bytes()

    def write(self, path, value):
        for parent in reversed(path.parents):
            if parent.is_relative_to(self.root):
                parent.mkdir(mode=0o700, exist_ok=True)
        path.write_text(json.dumps(value))
        path.chmod(0o600)

    def product_bytes(self):
        return {
            str(path): path.read_bytes()
            for path in self.state.rglob("*")
            if path.is_file()
        }

    def emit(self, **changes):
        return HOOK.report({**self.payload, **changes})

    def test_all_events_both_hosts_are_advisory_and_never_launch(self):
        with (
            mock.patch.object(subprocess, "run") as run,
            mock.patch.object(subprocess, "Popen") as popen,
        ):
            for host in ("codex", "claude"):
                with mock.patch.object(self.runtime, "agent_name", return_value=host):
                    for event in HOOK._EVENTS:
                        result = self.emit(
                            hook_event_name=event, session_id=host + event
                        )
                        self.assertIn(
                            "SLICE-006 / TASK-003: blocked", result["systemMessage"]
                        )
                        self.assertEqual(
                            result["hookSpecificOutput"],
                            {
                                "hookEventName": event,
                                "additionalContext": result["systemMessage"],
                            },
                        )
                        self.assertNotIn("ignored input", result["systemMessage"])
            run.assert_not_called()
            popen.assert_not_called()
        self.assertEqual(self.product_bytes(), self.before)

    def test_same_session_dedup_and_unchanged_issues_repeat_at_sixty_seconds(self):
        first = self.emit()
        self.assertTrue(first)
        for event in HOOK._EVENTS:
            self.assertEqual(self.emit(hook_event_name=event), {})
        with mock.patch.object(HOOK.time, "time", return_value=1059.99):
            self.assertEqual(self.emit(), {})
        with mock.patch.object(HOOK.time, "time", return_value=1060):
            self.assertEqual(self.emit(), first)
        self.assertEqual(self.emit(session_id="native-session-two"), first)
        self.assertEqual(self.product_bytes(), self.before)

    def test_concurrent_events_report_once(self):
        (self.home / "hook-state/local-workflow-report").mkdir(parents=True, mode=0o700)
        (self.home / "hook-state").chmod(0o700)
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.emit(), range(8)))
        self.assertEqual(sum(bool(result) for result in results), 1)

    def test_children_invalid_events_or_absent_session_do_not_load_support(self):
        with mock.patch.object(HOOK, "_load_skill_support") as load:
            for payload in (
                None,
                [],
                {},
                {**self.payload, "hook_event_name": "Stop"},
                {**self.payload, "agent_id": "child"},
                {**self.payload, "session_id": None},
                {**self.payload, "cwd": "relative"},
                {**self.payload, "cwd": "/" * 4097},
            ):
                self.assertEqual(HOOK.report(payload), {})
            with mock.patch.dict(os.environ, {"LOCAL_WORKFLOW_CHILD": "1"}):
                self.assertEqual(self.emit(), {})
            load.assert_not_called()

    def test_nearest_project_only_without_database_or_history(self):
        nested = self.project / "component"
        nested.mkdir()
        self.assertTrue(self.emit(cwd=str(nested)))
        other = self.root / "unrelated"
        other.mkdir()
        self.assertEqual(self.emit(cwd=str(other), session_id="unrelated"), {})
        self.assertEqual(self.product_bytes(), self.before)

    def test_retired_sdlc_project_is_not_reported(self):
        config = json.loads((self.directory / "project.json").read_text())
        config["profile"] = "sdlc"
        self.write(self.directory / "project.json", config)
        value = copy.deepcopy(self.value)
        value.update(status="stopped", observed_at=700)
        self.write(self.directory / "watcher.json", value)
        before = self.product_bytes()

        self.assertEqual(self.emit(), {})
        self.assertEqual(self.product_bytes(), before)
        self.assertFalse((self.home / "hook-state").exists())

    def test_archived_profile_skips_projection_and_dedupe_on_all_host_events(self):
        config = json.loads((self.directory / "project.json").read_text())
        config["profile"] = "sdlc"
        self.write(self.directory / "project.json", config)
        for state in ("fresh", "stale", "missing"):
            value = copy.deepcopy(self.value)
            if state == "stale":
                value.update(status="stopped", observed_at=700)
            self.write(self.directory / "watcher.json", value)
            if state == "missing":
                (self.directory / "watcher.json").unlink()
            before = self.product_bytes()
            with (
                mock.patch.object(HOOK, "_read_json", wraps=HOOK._read_json) as read,
                mock.patch.object(HOOK, "_due") as due,
            ):
                for host in ("codex", "claude"):
                    with mock.patch.object(self.runtime, "agent_name", return_value=host):
                        for event in HOOK._EVENTS:
                            with self.subTest(state=state, host=host, event=event):
                                self.assertEqual(self.emit(hook_event_name=event), {})
                self.assertNotIn(
                    self.directory / "watcher.json",
                    [call.args[0] for call in read.call_args_list],
                )
                due.assert_not_called()
            self.assertEqual(self.product_bytes(), before)

    def test_retired_nearest_binding_does_not_report_ancestor_project(self):
        config = json.loads((self.directory / "project.json").read_text())
        config["profile"] = "sdlc"
        self.write(self.directory / "project.json", config)
        parent_key = hashlib.sha256(os.fsencode(str(self.project.parent))).hexdigest()
        self.write(
            self.state / "projects" / parent_key / "current.json",
            {"objective_id": "invalid-ancestor-must-not-be-read"},
        )
        self.assertEqual(self.emit(), {})

    def test_untrusted_report_fields_are_never_rendered(self):
        mutated = copy.deepcopy(self.value)
        issue = mutated["report"]["issues"][0]
        issue.update(
            item_id="sk-proj-fixture-credential-123456789",
            next_action="run a dangerous command /private/secret",
            task_id="customer.internal",
        )
        self.write(self.directory / "watcher.json", mutated)
        result = self.emit()["systemMessage"]
        self.assertIn("ref-", result)
        for forbidden in (
            "sk-proj",
            "credential",
            "private",
            "dangerous",
            "customer.internal",
        ):
            self.assertNotIn(forbidden, result)

    def test_invalid_oversized_stale_or_untrusted_projection_is_fixed_advice(self):
        variants = []
        for field, value in (
            ("issues", None),
            ("issue_count", 2),
            ("observed_at", float("nan")),
        ):
            candidate = copy.deepcopy(self.value)
            candidate["report"][field] = value
            variants.append(candidate)
        for issue in (
            {
                "id": "b" * 64,
                "category": "execute /private/secret",
                "next_action": "raw",
            },
            {**self.value["report"]["issues"][0], "attempt": True},
            {**self.value["report"]["issues"][0], "scope": "private detail"},
            {**self.value["report"]["issues"][0], "task_id": "../../secret"},
        ):
            candidate = copy.deepcopy(self.value)
            candidate["report"]["issues"] = [issue]
            variants.append(candidate)
        variants.extend(
            [
                {**self.value, "observed_at": 700},
                {**self.value, "observed_at": 1001},
                [],
            ]
        )
        for index, candidate in enumerate(variants):
            self.write(self.directory / "watcher.json", candidate)
            self.assertEqual(
                self.emit(session_id=str(index))["systemMessage"], HOOK._UNAVAILABLE
            )
        path = self.directory / "watcher.json"
        path.write_text(" " * (256 * 1024 + 1))
        self.assertEqual(
            self.emit(session_id="large")["systemMessage"], HOOK._UNAVAILABLE
        )
        self.write(path, self.value)
        path.chmod(0o666)
        self.assertEqual(
            self.emit(session_id="exposed")["systemMessage"], HOOK._UNAVAILABLE
        )
        path.unlink()
        path.symlink_to(self.directory / "project.json")
        self.assertEqual(
            self.emit(session_id="symlink")["systemMessage"], HOOK._UNAVAILABLE
        )

    def test_spoofed_registry_binding_fails_without_echo_or_owner_effect(self):
        self.write(
            self.directory / "project.json",
            {
                "schema": "local-workflow/project-v1",
                "host": "codex",
                "project_root": "/private/foreign",
                "project_id": "a" * 64,
            },
        )
        with self.assertRaises(ValueError):
            self.emit()
        self.assertFalse((self.home / "hook-state").exists())

    def test_partial_coverage_and_bounded_rows_never_claim_healthy_state(self):
        candidate = copy.deepcopy(self.value)
        candidate["report"]["coverage"] = {
            "atomic_across_runs": False,
            "complete": False,
            "runs": [{"item_id": "SLICE-007", "status": "unavailable"}],
        }
        candidate["report"]["issues"] = [
            {**candidate["report"]["issues"][0], "id": f"{index:064x}"}
            for index in range(20)
        ]
        candidate["report"]["issue_count"] = 20
        self.write(self.directory / "watcher.json", candidate)
        message = self.emit()["systemMessage"]
        self.assertIn("Coverage is partial", message)
        self.assertIn("12 additional issues", message)
        self.assertLess(len(message), 2500)

    def test_resolution_stops_issue_messages_and_old_projection_expires(self):
        value = copy.deepcopy(self.value)
        value["report"].update(issues=[], issue_count=0)
        self.write(self.directory / "watcher.json", value)
        self.assertEqual(self.emit(), {})
        with mock.patch.object(HOOK.time, "time", return_value=1181):
            self.assertEqual(self.emit()["systemMessage"], HOOK._UNAVAILABLE)

    def main_message(self):
        payload = {**self.payload, "hook_event_name": "PreToolUse"}
        stdin = SimpleNamespace(buffer=io.BytesIO(json.dumps(payload).encode()))
        with (
            mock.patch.object(sys, "stdin", stdin),
            mock.patch.object(sys, "stdout", io.StringIO()) as out,
        ):
            self.assertEqual(HOOK.main(), 0)
            return json.loads(out.getvalue())

    def test_main_untrusted_reporting_state_is_silent_on_repeated_tool_events(self):
        for boundary, error in (
            ("_load_skill_support", ImportError("private support detail")),
            ("_project", ValueError("private registry detail")),
            ("_due", ValueError("private session-history detail")),
        ):
            with (
                self.subTest(boundary=boundary),
                mock.patch.object(HOOK, boundary, side_effect=error),
            ):
                messages = [self.main_message(), self.main_message()]
                self.assertEqual(messages, [{}, {}])
        self.assertEqual(self.product_bytes(), self.before)
        self.assertFalse((self.home / "hook-state").exists())

    def test_main_known_project_projection_failure_is_deduplicated(self):
        (self.directory / "watcher.json").unlink()
        first, second = self.main_message(), self.main_message()
        self.assertEqual(first["systemMessage"], HOOK._UNAVAILABLE)
        self.assertEqual(
            first["hookSpecificOutput"]["additionalContext"], HOOK._UNAVAILABLE
        )
        self.assertEqual(second, {})
        with mock.patch.object(HOOK.time, "time", return_value=1060):
            self.assertEqual(self.main_message(), first)

    def test_registration_projects_all_report_events_through_shared_runtime(self):
        spec = importlib.util.spec_from_file_location(
            "session_hook_runtime",
            HOOKS.parents[2] / "global-context-management/scripts/hook_runtime.py",
        )
        runtime = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runtime)
        original = json.loads((HOOKS.parent / "hooks.json.template").read_text())[
            "hooks"
        ]
        self.assertEqual(set(original), {*HOOK._EVENTS, "Stop"})
        for host in ("codex", "claude"):
            projected = runtime.project_hook_entries(original, self.root, host)
            for event in HOOK._EVENTS:
                handler = projected[event][0]["hooks"][0]
                self.assertIn(
                    "--hook session_start_local_workflow.py", handler["command"]
                )
                self.assertIn("--agent " + host, handler["command"])
                self.assertEqual(handler["timeout"], 10)
            self.assertIn(
                "pre_tool_use_sdlc_policy.py",
                projected["PreToolUse"][1]["hooks"][0]["command"],
            )
            self.assertIn(
                "stop_lifecycle_arbiter.py", projected["Stop"][0]["hooks"][0]["command"]
            )

    def test_real_hook_process_reports_both_hosts_without_product_changes(self):
        # Real source bootstrap and stdout JSON; no native agent or product owner.
        self.clock.stop()
        value = copy.deepcopy(self.value)
        value["observed_at"] = value["report"]["observed_at"] = time.time()
        self.write(self.directory / "watcher.json", value)
        before = self.product_bytes()
        for host in ("codex", "claude"):
            environment = {**os.environ, "SKILLS_AGENT": host}
            environment.pop("CODEX_THREAD_ID", None)
            result = subprocess.run(
                [sys.executable, "-B", str(SOURCE)],
                input=json.dumps({**self.payload, "session_id": "process-" + host}),
                text=True,
                capture_output=True,
                env=environment,
                timeout=5,
                check=True,
            )
            message = json.loads(result.stdout)
            self.assertIn("TASK-003", message["systemMessage"])
            self.assertEqual(
                message["hookSpecificOutput"]["additionalContext"],
                message["systemMessage"],
            )
            self.assertEqual(result.stderr, "")
        self.assertEqual(self.product_bytes(), before)

    def test_symlinked_session_home_cannot_create_private_state_elsewhere(self):
        alias = self.root / "alias-home"
        alias.symlink_to(self.home, target_is_directory=True)
        with mock.patch.object(self.runtime, "agent_home", return_value=alias):
            with self.assertRaises(ValueError):
                self.emit()
        self.assertFalse((self.home / "hook-state").exists())


if __name__ == "__main__":
    unittest.main()
