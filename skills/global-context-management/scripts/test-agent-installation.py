#!/usr/bin/env python3
"""Isolated installer, shared runtime and native packaging regression tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

_support_bootstrap = Path(__file__).resolve().parents[1] / "assets/trusted_runtime_bootstrap.py.template"
exec(compile(_support_bootstrap.read_bytes(), str(_support_bootstrap), "exec"))
_load_skill_support("projector", __file__, 'global-context-management/scripts/test-agent-installation.py', source_only=True)  # noqa: F821 — verified bootstrap precedes runtime imports

from agent_runtime import agent_home, native_session_id, normalize_payload, state_edit_only  # noqa: E402 — verified bootstrap precedes runtime imports
from hook_runtime import OWNERS, bind_claude_bash, bound_claude_stop, payload_files, plugin_runtime, project_hook_entries  # noqa: E402 — verified bootstrap precedes runtime imports
import hook_runtime  # noqa: E402


from test_retire_workflow_capture import RetirementTests  # noqa: E402,F401 — both-host retirement suite

ROOT = Path(__file__).resolve().parents[2]
PROMPT_ID = "550e8400-e29b-41d4-a716-446655440000"


class RuntimeTests(unittest.TestCase):
    def test_native_stream_exec_preserves_host_io_and_has_no_adapter_timeout(self):
        class Executed(RuntimeError):
            pass

        with patch.object(hook_runtime, "validate_plugin_root", return_value=ROOT), \
                patch.object(hook_runtime, "plugin_runtime", return_value=ROOT), \
                patch.object(hook_runtime.subprocess, "run", side_effect=AssertionError("buffered subprocess")), \
                patch.object(hook_runtime.os, "execve", side_effect=Executed) as execute:
            with self.assertRaises(Executed):
                hook_runtime.main(["--agent", "codex", "--hook", "implement_dispatch_heartbeat.py",
                                   "--plugin-root", str(ROOT), "--native-stream"])
            binary, argv, env = execute.call_args.args
            self.assertEqual(binary, sys.executable)
            self.assertEqual(argv, [sys.executable, "-B", str(ROOT / "implement/assets/hooks/implement_dispatch_heartbeat.py")])
            self.assertEqual(env["SKILLS_AGENT"], "codex")
            self.assertEqual(env["PYTHONDONTWRITEBYTECODE"], "1")

    def test_native_stream_rejects_wrong_mode_or_host_before_execution(self):
        import contextlib
        import io
        for host, hook, flags in (("claude", "implement_dispatch_heartbeat.py", ["--native-stream"]),
                                  ("codex", "implement_dispatch_heartbeat.py", []),
                                  ("codex", "commit_intent.py", ["--native-stream"])):
            with patch.object(hook_runtime.os, "execve") as execute, contextlib.redirect_stdout(io.StringIO()) as output:
                hook_runtime.main(["--agent", host, "--hook", hook, "--plugin-root", str(ROOT), *flags])
                execute.assert_not_called()
                self.assertIs(json.loads(output.getvalue())["continue"], False)

    def test_plugin_runtime_rejects_unsafe_paths_and_payloads(self):
        for agent in ("codex", "claude"):
            for unsafe in ("root", "ancestor", "symlink", "payload", "hardlink"):
                with self.subTest(agent=agent, unsafe=unsafe), tempfile.TemporaryDirectory() as temp:
                    base = Path(temp).resolve()
                    data = base / "data"
                    data.mkdir(mode=0o700)
                    env = {"PLUGIN_DATA": str(data), "CLAUDE_PLUGIN_DATA": str(data),
                           "CODEX_HOME": str(base / "codex"), "CLAUDE_CONFIG_DIR": str(base / "claude")}
                    with patch.dict(os.environ, env):
                        runtime = plugin_runtime(ROOT, agent)
                        if unsafe == "root":
                            runtime.chmod(0o777)
                        elif unsafe == "ancestor":
                            data.chmod(0o777)
                        elif unsafe == "symlink":
                            alias = base / "alias"
                            alias.symlink_to(data, target_is_directory=True)
                            os.environ["PLUGIN_DATA" if agent == "codex" else "CLAUDE_PLUGIN_DATA"] = str(alias)
                        elif unsafe == "payload":
                            (runtime / "commit_intent.py").chmod(0o666)
                        else:
                            os.link(runtime / "commit_intent.py", base / "linked.py")
                        with self.assertRaises(ValueError):
                            plugin_runtime(ROOT, agent)

    def test_continuation_counter_rejects_writable_file(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(Path(temp).resolve())}):
            payload = {"session_id": "session", "turn_id": PROMPT_ID}
            bound_claude_stop(payload, {"decision": "block"})
            counter = next(Path(temp).rglob("stop-count.json"))
            counter.chmod(0o666)
            before = counter.read_bytes()
            with self.assertRaises(ValueError):
                bound_claude_stop(payload, {"decision": "block"})
            self.assertEqual(before, counter.read_bytes())

    def test_standalone_runtime_rejects_unsafe_or_ambient_modules(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp).resolve()
            script = base / "skill/scripts/commit_transaction.py"
            script.parent.mkdir(parents=True)
            shutil.copyfile(ROOT / "commit/scripts/commit_transaction.py", script)
            marker = base / "executed"
            ambient = base / "agent_runtime.py"
            ambient.write_text(f"from pathlib import Path\nPath({str(marker)!r}).touch()\n")
            for agent in ("codex", "claude"):
                home = base / agent
                hooks = home / "hooks"
                hooks.mkdir(parents=True)
                for name in ("trusted_runtime.py", "hook_runtime.py", "task_state_permissions.py", "git_environment.py"):
                    shutil.copyfile(ROOT / "global-context-management/scripts" / name, hooks / name)
                module = hooks / "agent_runtime.py"
                env = {**os.environ, "HOME": str(base), "CODEX_HOME": str(base / "codex"),
                       "CLAUDE_CONFIG_DIR": str(base / "claude"), "SKILLS_AGENT": agent, "PYTHONPATH": str(base)}
                env.pop("CODEX_THREAD_ID", None)
                for unsafe in ("missing", "symlink", "writable"):
                    with self.subTest(agent=agent, unsafe=unsafe):
                        if unsafe == "symlink":
                            module.symlink_to(ambient)
                        elif unsafe == "writable":
                            module.write_bytes(ambient.read_bytes())
                            module.chmod(0o666)
                        completed = subprocess.run([sys.executable, "-B", str(script), "--help"], cwd=base,
                                                   env=env, capture_output=True, text=True, timeout=15)
                        self.assertNotEqual(completed.returncode, 0)
                        self.assertTrue(any(message in completed.stderr for message in ("unsafe", "unavailable", "No such file", "incomplete")), completed.stderr)
                        self.assertFalse(marker.exists())
                        module.unlink(missing_ok=True)

    def test_worker_identity_composes_with_auth_rewrite_and_preserves_denial(self):
        payload = {"session_id": "parent", "tool_input": {"command": "original", "timeout": 1000}}
        rewritten = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "updatedInput": {"command": "printf auth"}}}
        identities = []
        for worker in ("one", "two"):
            result = bind_claude_bash({**payload, "agent_id": worker}, rewritten)
            data = result["hookSpecificOutput"]["updatedInput"]
            self.assertEqual(data["timeout"], 1000)
            self.assertTrue(data["command"].endswith("printf auth"))
            command = data["command"].removesuffix("printf auth") + 'printf "%s" "$SKILLS_SESSION_ID"'
            identities.append(subprocess.run(["bash", "-c", command], check=True, capture_output=True, text=True).stdout)
        self.assertNotEqual(*identities)
        denied = {"hookSpecificOutput": {"permissionDecision": "deny"}}
        self.assertEqual(bind_claude_bash(payload, denied), denied)

    def test_projection_does_not_adopt_a_custom_command_with_managed_basename(self):
        hooks = {"PreToolUse": [{"hooks": [{"type": "command", "command": "python3 /custom/commit_intent.py"}]}]}
        self.assertEqual(project_hook_entries(hooks, Path("/tmp/home"), "codex"), hooks)
        with self.assertRaises(ValueError):
            project_hook_entries(hooks, Path("/tmp/home"), "claude")

    def test_host_roots_and_native_identity_are_disjoint(self):
        with patch.dict(os.environ, {"CODEX_HOME": "/tmp/codex-home", "CLAUDE_CONFIG_DIR": "/tmp/claude-home",
                                     "CODEX_THREAD_ID": "codex-session", "SKILLS_SESSION_ID": "claude-session"}):
            for agent in ("codex", "claude"):
                with patch.dict(os.environ, {"SKILLS_AGENT": agent}):
                    if agent == "claude":
                        os.environ.pop("CODEX_THREAD_ID", None)
                    self.assertEqual(agent_home(), Path(f"/tmp/{agent}-home"))
                    self.assertEqual(native_session_id(), f"{agent}-session")

    def test_claude_projection_omits_codex_context_limit_only(self):
        home = Path("/tmp/home")
        hooks = {"SessionStart": [{"hooks": [{
            "type": "command", "command": "python3 /tmp/home/hooks/project_specs_lifecycle.py",
            "timeout": 30, "additionalContextLimit": 1600,
        }]}]}
        codex = project_hook_entries(hooks, home, "codex")
        self.assertEqual(codex["SessionStart"][0]["hooks"][0]["additionalContextLimit"], 1600)
        claude = project_hook_entries(hooks, home, "claude")
        handler = claude["SessionStart"][0]["hooks"][0]
        self.assertNotIn("additionalContextLimit", handler)
        self.assertEqual(handler["timeout"], 30)
        self.assertEqual(project_hook_entries(claude, home, "claude"), claude)
        handler["additionalContextLimit"] = 1600
        self.assertNotIn("additionalContextLimit", project_hook_entries(claude, home, "claude")["SessionStart"][0]["hooks"][0])

    def test_native_prompt_identity_and_invocation(self):
        payload = {"session_id": "session", "prompt_id": PROMPT_ID,
                   "hook_event_name": "UserPromptSubmit", "prompt": "/skills:commit"}
        self.assertEqual(normalize_payload(payload, "claude")["turn_id"], PROMPT_ID)
        self.assertEqual(normalize_payload(payload, "claude")["prompt"], "$commit")
        missing = normalize_payload({"turn_id": "untrusted"}, "claude")
        self.assertNotIn("turn_id", missing)
        self.assertEqual(normalize_payload({"prompt": "explain /skills:commit"}, "claude")["prompt"],
                         "explain /skills:commit")
        self.assertTrue(normalize_payload({**payload, "agent_id": "worker"}, "claude")["is_subagent"])
        self.assertEqual(normalize_payload({"turn_id": PROMPT_ID}, "codex")["turn_id"], PROMPT_ID)
        self.assertNotIn("turn_id", normalize_payload({"prompt_id": PROMPT_ID}, "codex"))

    def test_claude_state_write_exception_is_narrow(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp) / "current.md"
            payload = {"_skills_host": "claude", "tool_name": "Write",
                       "tool_input": {"file_path": str(state), "content": "state"}}
            self.assertTrue(state_edit_only(payload, state))
            state.write_text("state")
            self.assertFalse(state_edit_only(payload, state))
            payload.update(tool_name="Edit", tool_input={"file_path": str(state), "old_string": "state", "new_string": "new"})
            self.assertTrue(state_edit_only(payload, state))
            payload["tool_input"]["replace_all"] = True
            self.assertFalse(state_edit_only(payload, state))

    def test_plugin_runtime_is_complete_and_rejects_drift(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"CLAUDE_PLUGIN_DATA": temp, "CLAUDE_CONFIG_DIR": str(Path(temp) / "home")}):
            runtime = plugin_runtime(ROOT, "claude")
            self.assertEqual(set(payload_files(ROOT, tuple(owner for owner in OWNERS if owner != "implement"))), {str(p.relative_to(runtime)) for p in runtime.rglob("*") if p.is_file()})
            self.assertEqual(runtime, plugin_runtime(ROOT, "claude"))
            (runtime / "commit_intent.py").write_text("changed")
            with self.assertRaises(ValueError):
                plugin_runtime(ROOT, "claude")

    def test_plugin_rejects_existing_direct_local_hook_registration(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp) / "home"
            home.mkdir()
            (home / "hooks.json").write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{
                "type": "command", "command": 'python3 "${CODEX_HOME:-$HOME/.codex}/hooks/stop_lifecycle_arbiter.py"'
            }]}]}}))
            with patch.dict(os.environ, {"CODEX_HOME": str(home), "PLUGIN_DATA": temp}):
                with self.assertRaises(ValueError):
                    plugin_runtime(ROOT, "codex")
            self.assertFalse((Path(temp) / "hook-runtimes").exists())

    def test_concurrent_plugin_initialization_and_stop_limit(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"CLAUDE_PLUGIN_DATA": temp, "CLAUDE_CONFIG_DIR": str(Path(temp) / "home")}):
            with ThreadPoolExecutor(max_workers=4) as pool:
                paths = list(pool.map(lambda _: plugin_runtime(ROOT, "claude"), range(4)))
            self.assertEqual(len(set(paths)), 1)
            payload = {"session_id": "session", "turn_id": PROMPT_ID}
            for _ in range(7):
                self.assertEqual(bound_claude_stop(payload, {"decision": "block", "reason": "pending"})["decision"], "block")
            self.assertIs(bound_claude_stop(payload, {"decision": "block"})["continue"], False)
            self.assertEqual(bound_claude_stop({**payload, "turn_id": "new-native-prompt"}, {"decision": "block"})["decision"], "block")



if __name__ == "__main__":
    unittest.main()
