"""Disposable CLI/process oracles; no real native agent or authentication calls."""

from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock


SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
from local_workflow import hosts  # noqa: E402


SESSION = "550e8400-e29b-41d4-a716-446655440000"
SCHEMA = {"type": "object", "properties": {"status": {"type": "string"}},
          "required": ["status"], "additionalProperties": False}


@unittest.skipUnless(os.name == "posix", "owned process groups require POSIX")
class HostsTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="local-workflow-hosts-test-")
        self.root = Path(self.directory.name).resolve()
        self.cwd = self.root / "checkout"
        self.cwd.mkdir()
        self.artifacts = self.root / "artifacts"
        self.patches = [mock.patch.object(hosts, "_memory_sample", return_value={"status": "normal"}),
                        mock.patch.object(hosts, "STOP_GRACE", 0.02),
                        mock.patch.object(hosts, "CLEANUP_TIMEOUT", 0.5)]
        for patch in self.patches:
            patch.start()
        self.addCleanup(self.directory.cleanup)
        for patch in self.patches:
            self.addCleanup(patch.stop)

    def fake(self, body):
        script = self.root / "fake-cli"
        script.write_text(f"#!{sys.executable}\nimport json,os,sys,time,subprocess,signal\n{body}\n")
        script.chmod(0o700)
        return script

    def codex(self, *, end=True, final=None):
        final = {"status": "implemented"} if final is None else final
        events = [{"type": "thread.started", "thread_id": SESSION},
                  {"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps(final)}}]
        if end:
            events.append({"type": "turn.completed", "usage": {"input_tokens": 4}})
        return events

    def emit(self, events):
        return "\n".join(f"print({json.dumps(json.dumps(event))}, flush=True)" for event in events)

    def execute(self, body, host="codex", **kwargs):
        return hosts.execute(host, self.cwd, "perform the assigned task", self.artifacts,
                             schema=SCHEMA, executable=self.fake(body), timeout_seconds=5, **kwargs)

    def durable(self):
        return "\n".join(file.read_text() for file in self.artifacts.iterdir())

    def test_command_preserves_configuration_and_explicit_resume(self):
        schema = self.root / "schema.json"
        schema.write_text(json.dumps(SCHEMA))
        command = hosts.build_command("codex", self.cwd, "-prompt", schema)
        self.assertEqual(command[:5], ["codex", "exec", "--cd", str(self.cwd), "--json"])
        self.assertEqual(command[-2:], ["--", "-prompt"])
        forbidden = {"--model", "--config", "--trust", "--ignore-rules", "--full-auto",
                     "--dangerously-bypass-approvals-and-sandbox", "--last", "--continue"}
        self.assertFalse(forbidden.intersection(command))
        resumed = hosts.build_command("codex", self.cwd, "next", schema, True, SESSION)
        self.assertLess(resumed.index("--sandbox"), resumed.index("resume"))
        self.assertEqual(resumed[resumed.index("resume") + 1], SESSION)
        self.assertEqual(resumed[resumed.index("--sandbox") + 1], "read-only")
        claude = hosts.build_command("claude", self.cwd, "next", SCHEMA, True, SESSION)
        self.assertIn("--resume", claude)
        self.assertIn("Read,Grep,Glob", claude)
        self.assertIn("--permission-prompts", claude)
        self.assertNotIn("--allowedTools", claude)
        self.assertNotIn("--permission-mode", claude)
        self.assertFalse(forbidden.intersection(claude))

    def test_invalid_arguments_fail_before_launch(self):
        with self.assertRaises(ValueError):
            hosts.build_command("other", self.cwd, "p", None)
        with self.assertRaises(ValueError):
            hosts.build_command("codex", self.cwd, "p", None, session_id="--last")
        with self.assertRaises(ValueError):
            hosts.run_command([sys.executable], self.cwd, self.artifacts, float("nan"))
        self.assertFalse(self.artifacts.exists())

    def test_codex_supports_non_git_folder_without_changing_permissions(self):
        body = ("assert '--skip-git-repo-check' in sys.argv\n"
                "assert '--trust' not in sys.argv\n"
                "assert '--dangerously-bypass-approvals-and-sandbox' not in sys.argv\n"
                + self.emit(self.codex()))
        self.assertFalse((self.cwd / '.git').exists())
        result = self.execute(body, readonly=True)
        self.assertEqual(result["status"], "succeeded")
        command = hosts.build_command("codex", self.cwd, "resume task", None, session_id=SESSION)
        self.assertEqual(command.count("--skip-git-repo-check"), 1)
        self.assertNotIn("--skip-git-repo-check", hosts.build_command("claude", self.cwd, "task", None))

    def test_native_failure_returns_sanitized_stderr_only_in_memory(self):
        diagnostic = ("cannot run in the selected folder\n"
                      "API_KEY=diagnostic-only-sensitive-value\n"
                      "Authorization: Bearer diagnostic-only-token\n")
        body = f"os.write(2,{diagnostic.encode()!r}); os.write(1,b'raw-tool-transcript'); sys.exit(1)"
        result = self.execute(body)
        self.assertNotEqual(result["status"], "succeeded")
        self.assertIn("cannot run in the selected folder", result["stderr"])
        self.assertNotIn("diagnostic-only-sensitive-value", result["stderr"])
        self.assertNotIn("diagnostic-only-token", result["stderr"])
        self.assertNotIn("stdout", result)
        self.assertNotIn("_capture", result)
        for value in ("cannot run in the selected folder", "diagnostic-only-sensitive-value",
                      "diagnostic-only-token", "raw-tool-transcript"):
            self.assertNotIn(value, self.durable())

    def test_partial_chunks_extract_exact_codex_terminal_without_logging_payloads(self):
        secret = "never-persist-this-tool-payload-123456"
        events = self.codex()
        events.insert(1, {"type": "item.completed", "item": {"type": "command_execution",
                                                          "command": secret, "aggregated_output": secret}})
        raw = "".join(json.dumps(event) + "\n" for event in events).encode()
        body = f"raw={raw!r}\nfor i in range(0,len(raw),7): os.write(1,raw[i:i+7])"
        seen = []
        result = self.execute(body, on_event=seen.append)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["native_session"], SESSION)
        self.assertEqual(result["result"], {"status": "implemented"})
        self.assertTrue(result["terminal"])
        self.assertTrue(result["quiescent"])
        self.assertNotIn(secret, self.durable())
        self.assertNotIn("implemented", self.durable())
        self.assertNotIn(secret, json.dumps(seen))
        self.assertTrue(any(event["event"] == "launch" for event in seen))
        self.assertEqual(next(event["native_session"] for event in seen
                              if event["event"] == "native_session"), SESSION)
        for file in self.artifacts.iterdir():
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)

    def test_exact_claude_structured_output_not_summary_or_tool_message(self):
        events = [{"type": "system", "subtype": "init", "session_id": SESSION},
                  {"type": "assistant", "message": {"content": [{"type": "text", "text": "not final"}]}},
                  {"type": "result", "subtype": "success", "is_error": False,
                   "session_id": SESSION, "result": "different summary",
                   "structured_output": {"status": "implemented"}, "permission_denials": []}]
        result = self.execute(self.emit(events), host="claude")
        self.assertEqual(result["result"], {"status": "implemented"})
        self.assertEqual(result["status"], "succeeded")

    def test_permission_denial_blocks_even_if_claude_reports_success(self):
        event = {"type": "result", "subtype": "success", "is_error": False,
                 "session_id": SESSION, "structured_output": {"status": "implemented"},
                 "permission_denials": [{"tool_name": "Bash", "tool_input": {"command": "secret"}}]}
        result = self.execute(self.emit([event]), host="claude")
        self.assertEqual(result["status"], "blocked")
        self.assertIsNone(result["result"])
        self.assertNotIn("tool_input", self.durable())

    def test_native_auth_failure_is_reported_without_config_change(self):
        result = self.execute("print('Please log in',file=sys.stderr); sys.exit(1)")
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(list(self.cwd.iterdir()), [])

    def test_exit_zero_before_terminal_is_unknown(self):
        result = self.execute(self.emit(self.codex(end=False)))
        self.assertEqual(result["exitcode"], 0)
        self.assertEqual(result["status"], "unknown")
        self.assertFalse(result["terminal"])
        self.assertTrue(result["quiescent"])

    def test_partial_last_frame_is_not_a_terminal(self):
        events = self.codex()
        body = self.emit(events[:-1]) + f"\nos.write(1,{json.dumps(events[-1]).encode()!r})"
        result = self.execute(body)
        self.assertEqual(result["status"], "unknown")

    def test_large_frame_is_drained_but_cannot_be_accepted(self):
        body = "os.write(1,b'x'*(1024*1024+17)+b'\\n')\n" + self.emit(self.codex())
        result = self.execute(body)
        self.assertEqual(result["status"], "unknown")
        self.assertGreater(result["logmetadata"]["stdout"]["bytes"], hosts.FRAME_LIMIT)
        self.assertLess(sum(file.stat().st_size for file in self.artifacts.iterdir()), 12000)

    def test_duplicate_terminal_or_later_work_is_rejected(self):
        events = self.codex() + [{"type": "item.completed", "item": {"type": "file_change"}}]
        result = self.execute(self.emit(events))
        self.assertEqual(result["status"], "unknown")

    def test_schema_requested_requires_claude_structured_field(self):
        result = self.execute(self.emit([{"type": "result", "subtype": "success", "is_error": False,
                                          "session_id": SESSION, "result": '{"status":"implemented"}'}]),
                              host="claude")
        self.assertEqual(result["status"], "unknown")

    def test_failed_terminal_is_not_success(self):
        result = self.execute(self.emit(self.codex()[:-1] + [{"type": "turn.failed", "error": {"message": "failed"}}]))
        self.assertEqual(result["status"], "failed")
        self.assertIsNone(result["result"])

    def test_timeout_and_cancel_kill_exact_group(self):
        for operation in ("timeout", "cancel"):
            with self.subTest(operation=operation):
                artifacts = self.root / operation
                launched = []
                start = time.monotonic()
                result = hosts.run_command(
                    [sys.executable, "-c", "import time; time.sleep(60)"], self.cwd, artifacts,
                    0.18 if operation == "timeout" else 10, on_event=launched.append,
                    cancelled=(lambda: time.monotonic() - start > 0.18) if operation == "cancel" else None,
                )
                self.assertEqual(result["status"], "timed_out" if operation == "timeout" else "cancelled")
                self.assertTrue(result["quiescent"])
                group = next(event["process_group"] for event in launched if event["event"] == "launch")
                with self.assertRaises(ProcessLookupError):
                    os.killpg(group, 0)

    def test_cli_exit_does_not_leave_same_group_child_running(self):
        child = self.root / "child.pid"
        code = "import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); time.sleep(60)"
        body = (f"p=subprocess.Popen([sys.executable,'-c',{code!r}]); "
                f"open({str(child)!r},'w').write(str(p.pid)); time.sleep(.1)\n" + self.emit(self.codex()))
        events = []
        result = self.execute(body, on_event=events.append)
        self.assertTrue(child.exists())
        # A zombie not yet reaped by the OS is unknown, never a false success.
        self.assertIn(result["status"], {"succeeded", "unknown"})
        if result["status"] == "succeeded":
            group = next(event["process_group"] for event in events if event["event"] == "launch")
            with self.assertRaises(ProcessLookupError):
                os.killpg(group, 0)
        else:
            self.assertEqual(result["reason"], "cleanup_unverified")

    def test_escaped_child_holding_pipe_makes_cleanup_unknown(self):
        child = self.root / "escaped.pid"
        body = ("p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'],start_new_session=True); "
                f"open({str(child)!r},'w').write(str(p.pid))\n" + self.emit(self.codex()))
        try:
            result = self.execute(body)
            self.assertEqual(result["status"], "unknown")
            self.assertFalse(result["quiescent"])
        finally:
            if child.exists():
                # This fixture explicitly owns this escaped group; the adapter
                # does not infer ownership or kill unrelated processes.
                try:
                    os.killpg(int(child.read_text()), signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def test_unrelated_process_is_not_stopped(self):
        sibling = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                   start_new_session=True)
        try:
            result = hosts.run_command([sys.executable, "-c", "import time; time.sleep(60)"],
                                       self.cwd, self.artifacts, 0.12)
            self.assertEqual(result["status"], "timed_out")
            self.assertIsNone(sibling.poll())
        finally:
            sibling.kill()
            sibling.wait()

    def test_launch_callback_precedes_command_effects(self):
        marker = self.cwd / "effect"
        observed = []
        def callback(event):
            if event["event"] == "launch":
                observed.append(not marker.exists())
                self.assertTrue((self.artifacts / "launch.json").is_file())
                raise RuntimeError("callback refuses launch")
        result = hosts.run_command([sys.executable, "-c", f"open({str(marker)!r},'w').write('effect')"],
                                   self.cwd, self.artifacts, 5, on_event=callback)
        self.assertEqual(observed, [True])
        self.assertFalse(marker.exists())
        self.assertEqual(result["status"], "unknown")
        self.assertTrue(result["quiescent"])

    def test_memory_unknown_blocks_before_command_and_warning_continues(self):
        with mock.patch.object(hosts, "_memory_sample", return_value={"status": "unknown"}):
            result = hosts.run_command([sys.executable, "-c", "print('ok')"], self.cwd, self.artifacts, 5)
        self.assertEqual(result["status"], "blocked")
        self.assertIsNone(result["exitcode"])
        self.assertNotIn('"event":"launch"', self.durable())
        with mock.patch.object(hosts, "_memory_sample", return_value={"status": "warning"}):
            result = hosts.run_command([sys.executable, "-c", "print('ok')"], self.cwd, self.root / "warning", 5)
        self.assertEqual(result["status"], "succeeded")

    def test_memory_critical_stops_owned_work(self):
        with mock.patch.object(hosts, "MEMORY_INTERVAL", 0.02), mock.patch.object(
            hosts, "_memory_sample", side_effect=[{"status": "normal"}, {"status": "critical"}]
        ):
            result = hosts.run_command([sys.executable, "-c", "import time; time.sleep(60)"],
                                       self.cwd, self.artifacts, 5)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["reason"], "memory_critical")
        self.assertTrue(result["quiescent"])

    def test_diagnostics_redact_sensitive_lines_without_persisting_any_output(self):
        value = "FAIL test_example\nAPI_KEY=some-sensitive-value\nAuthorization: Bearer another-value\nhttps://private.local/path"
        result = hosts.run_command([sys.executable, "-c", f"print({value!r}); raise SystemExit(7)"],
                                   self.cwd, self.artifacts, 5)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["exitcode"], 7)
        self.assertIn("FAIL test_example", result["stdout"])
        self.assertNotIn("some-sensitive-value", result["stdout"])
        self.assertNotIn("another-value", result["stdout"])
        self.assertNotIn("private.local", result["stdout"])
        self.assertNotIn("FAIL test_example", self.durable())
        self.assertNotIn("some-sensitive-value", self.durable())

    def test_large_check_output_is_bounded_and_digested(self):
        result = hosts.run_command([sys.executable, "-c", "import os; os.write(1,b'x'*2000000)"],
                                   self.cwd, self.artifacts, 5)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["logmetadata"]["stdout"]["bytes"], 2000000)
        self.assertLess(len(result["stdout"]), 200)

    def test_capability_probes_only_version_help(self):
        calls = self.root / "calls.jsonl"
        fake = self.fake(f"with open({str(calls)!r},'a') as out: out.write(json.dumps(sys.argv[1:])+'\\n')\n"
                         "print('codex-cli 0.172.0' if '--version' in sys.argv "
                         "else '--json --output-schema --skip-git-repo-check')")
        result = hosts.capabilities("codex", fake)
        self.assertTrue(result["supported"])
        self.assertEqual(result["version"], "0.172.0")
        self.assertEqual([json.loads(line) for line in calls.read_text().splitlines()],
                         [["--version"], ["exec", "--help"]])

    def test_existing_artifacts_prevent_accidental_reexecution(self):
        marker = self.cwd / "effect"
        argv = [sys.executable, "-c", f"open({str(marker)!r},'a').write('one')"]
        hosts.run_command(argv, self.cwd, self.artifacts, 5)
        with self.assertRaises(FileExistsError):
            hosts.run_command(argv, self.cwd, self.artifacts, 5)
        self.assertEqual(marker.read_text(), "one")

    def test_memory_helper_path_exists_in_source_catalog(self):
        self.assertTrue((Path(hosts.__file__).resolve().parents[3]
                         / "global-context-management/scripts/host_memory.py").is_file())

    def test_inspect_terminal_requires_exact_launch_binding_and_absent_group(self):
        result = self.execute(self.emit(self.codex()))
        inspected = hosts.inspect_invocation(self.artifacts)
        self.assertEqual(inspected["status"], "succeeded")
        self.assertTrue(inspected["quiescent"])
        self.assertEqual(inspected["invocation"], result["invocation"])
        self.assertFalse(inspected["result_available"])
        self.assertIsNone(inspected["result"])
        with mock.patch.object(hosts.os, "killpg", return_value=None):
            occupied = hosts.inspect_invocation(self.artifacts)
        self.assertEqual(occupied["status"], "unknown")
        self.assertFalse(occupied["quiescent"])
        terminal_path = self.artifacts / "terminal.json"
        terminal = json.loads(terminal_path.read_text())
        terminal["invocation"] = "f" * 32
        terminal_path.write_text(json.dumps(terminal))
        self.assertEqual(hosts.inspect_invocation(self.artifacts)["status"], "unknown")

    def test_inspect_missing_or_partial_terminal_never_infers_exit(self):
        self.artifacts.mkdir()
        self.assertEqual(hosts.inspect_invocation(self.artifacts)["status"], "unknown")
        (self.artifacts / "terminal.json").write_text('{"status":')
        self.assertFalse(hosts.inspect_invocation(self.artifacts)["quiescent"])

    def test_nonfinite_or_duplicate_native_json_cannot_succeed(self):
        for index, invalid in enumerate((b'{"type":"turn.completed","type":"turn.failed"}\n',
                                         b'{"type":"turn.completed","usage":NaN}\n',
                                         b'{"type":"turn.completed","usage":1e9999}\n')):
            with self.subTest(index=index):
                self.artifacts = self.root / f"invalid-{index}"
                result = self.execute(self.emit(self.codex()[:-1]) + f"\nos.write(1,{invalid!r})")
                self.assertEqual(result["status"], "unknown")

    def test_event_flood_is_bounded_without_losing_terminal(self):
        body = ("for i in range(4000): print('{\"type\":\"item.updated\"}',flush=True)\n"
                + self.emit(self.codex()))
        seen = []
        with mock.patch.object(hosts, "EVENT_LIMIT", 10):
            result = self.execute(body, on_event=seen.append)
        self.assertEqual(result["status"], "succeeded")
        self.assertLess(len(seen), 20)
        self.assertGreater(result["logmetadata"]["suppressed_events"], 3900)
        self.assertEqual(seen[-1]["event"], "terminal")

    def test_supervisor_heartbeat_does_not_claim_native_progress(self):
        seen = []
        with mock.patch.object(hosts, "HEARTBEAT_INTERVAL", 0.02):
            result = hosts.run_command([sys.executable, "-c", "import time; time.sleep(.12)"],
                                       self.cwd, self.artifacts, 5, on_event=seen.append)
        self.assertEqual(result["status"], "succeeded")
        heartbeat = next(event for event in seen if event["event"] == "heartbeat")
        self.assertEqual(heartbeat["observation"], "supervisor_running")
        self.assertNotIn("native_session", heartbeat)

    def test_anchor_initialization_cleanup_failure_cannot_claim_quiescence(self):
        with mock.patch.object(hosts, "_Group", side_effect=hosts._UnverifiedCleanup):
            result = hosts.run_command([sys.executable, "-c", "pass"], self.cwd, self.artifacts, 5)
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["reason"], "cleanup_unverified")
        self.assertFalse(result["quiescent"])

    def test_callback_exception_records_safe_type_and_stage_without_message(self):
        def callback(event):
            if event["event"] == "native_session":
                raise RuntimeError("sensitive-callback-message-do-not-persist")
        result = self.execute(self.emit(self.codex()) + "\ntime.sleep(.2)", on_event=callback)
        self.assertEqual(result["reason"], "supervision_failed")
        self.assertEqual(result["supervision_error"]["stage"], "event_callback")
        self.assertEqual(result["supervision_error"]["event"], "native_session")
        self.assertEqual(result["supervision_error"]["exception_type"], "RuntimeError")
        self.assertTrue(result["quiescent"])
        self.assertNotIn("sensitive-callback-message", self.durable())
        self.assertNotIn("sensitive-callback-message", json.dumps(result))

    def test_cancellation_probe_exception_is_distinct_from_native_failure(self):
        launched = False
        def callback(event):
            nonlocal launched
            if event["event"] == "launch":
                launched = True
        def cancelled():
            if launched:
                raise sqlite3.OperationalError("sensitive-database-path-do-not-persist")
            return False
        result = hosts.run_command([sys.executable, "-c", "import time; time.sleep(5)"],
                                   self.cwd, self.artifacts, 10, on_event=callback, cancelled=cancelled)
        self.assertEqual(result["supervision_error"]["stage"], "cancellation_check")
        self.assertEqual(result["supervision_error"]["exception_type"], "OperationalError")
        self.assertTrue(result["quiescent"])
        self.assertNotIn("sensitive-database-path", self.durable())

    def test_fresh_native_environment_selects_host_without_foreign_session(self):
        inherited = {"SKILLS_AGENT": "codex", "CODEX_THREAD_ID": "old-codex-session",
                     "SKILLS_SESSION_ID": "old-claude-session", "CODEX_HOME": "/selected-codex-home",
                     "CLAUDE_CONFIG_DIR": "/selected-claude-home", "SELECTED_MODEL_SETTING": "keep-me"}
        for host in ("codex", "claude"):
            with self.subTest(host=host), mock.patch.dict(os.environ, inherited):
                self.artifacts = self.root / host
                body = (f"assert os.environ['SKILLS_AGENT']=={host!r}\n"
                        "assert 'CODEX_THREAD_ID' not in os.environ\n"
                        "assert 'SKILLS_SESSION_ID' not in os.environ\n"
                        "assert os.environ['CODEX_HOME']=='/selected-codex-home'\n"
                        "assert os.environ['CLAUDE_CONFIG_DIR']=='/selected-claude-home'\n"
                        "assert os.environ['SELECTED_MODEL_SETTING']=='keep-me'\n")
                events = self.codex() if host == "codex" else [
                    {"type": "result", "subtype": "success", "is_error": False,
                     "session_id": SESSION, "structured_output": {"status": "implemented"}}
                ]
                result = self.execute(body + self.emit(events), host=host)
                self.assertEqual(result["status"], "succeeded")
                self.assertEqual(os.environ["CODEX_THREAD_ID"], "old-codex-session")
                self.assertEqual(os.environ["SKILLS_SESSION_ID"], "old-claude-session")


if __name__ == "__main__":
    unittest.main()
