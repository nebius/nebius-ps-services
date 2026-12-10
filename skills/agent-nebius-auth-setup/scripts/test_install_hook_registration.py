"""Native auth-hook packaging and disposable execution, with no credentials."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class AgentNebiusAuthHookInstallRegistrationTest(unittest.TestCase):
    def test_each_host_registers_auth_once_and_unrelated_command_passes(self):
        for host in ("codex", "claude"):
            with self.subTest(host=host), tempfile.TemporaryDirectory() as temporary:
                base = Path(temporary).resolve()
                env = {k: v for k, v in os.environ.items() if not k.startswith(("CODEX_", "CLAUDE_", "SKILLS_", "PLUGIN_"))}
                env.update(HOME=str(base), CODEX_HOME=str(base / "codex"), CLAUDE_CONFIG_DIR=str(base / "claude"),
                           PLUGIN_DATA=str(base / "data"), CLAUDE_PLUGIN_DATA=str(base / "data"))
                manifest = json.loads((ROOT / f".{host}-plugin/plugin.json").read_text())
                hooks = manifest["hooks"]["hooks"] if host == "codex" else manifest["hooks"]
                auth = [h for e in hooks["PreToolUse"] for h in e["hooks"] if "--hook pre_tool_use_nebius_auth.py " in h["command"]]
                self.assertEqual(len(auth), 1)
                self.assertEqual(auth[0]["timeout"], 30)
                payload = {"hook_event_name": "PreToolUse", "session_id": "fixture-session", "cwd": str(base),
                           "tool_name": "Bash", "tool_input": {"command": "printf fixture"}}
                result = subprocess.run([sys.executable, "-B", str(ROOT / "global-context-management/scripts/hook_runtime.py"),
                                         "--agent", host, "--hook", "pre_tool_use_nebius_auth.py", "--plugin-root", str(ROOT)],
                                        input=json.dumps(payload), env=env, text=True, capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                value = json.loads(result.stdout)
                self.assertIsNot(value.get("continue"), False, value)
                self.assertNotEqual(value.get("hookSpecificOutput", {}).get("permissionDecision"), "deny", value)
                self.assertFalse((base / host / "hooks.json").exists())


if __name__ == "__main__":
    unittest.main()
