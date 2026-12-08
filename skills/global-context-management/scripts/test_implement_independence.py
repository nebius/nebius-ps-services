"""Exercise plugin dispatch without optional SDLC source or ambient fallback.

All catalogs, native homes, plugin caches and hook inputs are disposable. No
hook supplied tool command is executed, and no installed user skill is changed.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

_bootstrap = (
    Path(__file__).resolve().parents[1] / "assets/trusted_runtime_bootstrap.py.template"
)
exec(compile(_bootstrap.read_bytes(), str(_bootstrap), "exec"))
_load_skill_support(  # noqa: F821 — injected verified bootstrap
    "projector",
    __file__,
    "global-context-management/scripts/test_implement_independence.py",
    source_only=True,
)

from hook_runtime import OWNERS, plugin_runtime  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


class ImplementIndependenceTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="implement-independent-")
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.catalog = self.base / "catalog"
        self.catalog.mkdir()
        # Keep exact native registrations, including stale SDLC entries, but
        # never copy any sdlc-* source. Generic hooks cannot import that closure.
        for owner in [name for name in OWNERS if name != "worktree"]:
            shutil.copytree(
                ROOT / owner,
                self.catalog / owner,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
            )
        (self.catalog / "worktree/assets").mkdir(parents=True)
        shutil.copy2(ROOT / "worktree/SKILL.md", self.catalog / "worktree/SKILL.md")
        shutil.copy2(ROOT / "worktree/assets/hooks.json.template", self.catalog / "worktree/assets/hooks.json.template")
        for host in ("codex", "claude"):
            shutil.copytree(ROOT / f".{host}-plugin", self.catalog / f".{host}-plugin")
        self.project = self.base / "project"
        self.project.mkdir()
        poison = self.base / "ambient"
        poison.mkdir()
        self.marker = self.base / "ambient-imported"
        for name in ("sqlite3", "sdlc_state", "local_workflow_context"):
            (poison / f"{name}.py").write_text(
                f"from pathlib import Path\nPath({str(self.marker)!r}).touch()\nraise RuntimeError('ambient import')\n"
            )
        self.environment = {
            **os.environ,
            "HOME": str(self.base / "home"),
            "CODEX_HOME": str(self.base / "codex"),
            "CLAUDE_CONFIG_DIR": str(self.base / "claude"),
            "PLUGIN_DATA": str(self.base / "codex-data"),
            "CLAUDE_PLUGIN_DATA": str(self.base / "claude-data"),
            "PYTHONPATH": str(poison),
            "PYTHONDONTWRITEBYTECODE": "1",
        }

    def invoke(self, host: str, hook: str, event: str, **extra: object) -> dict:
        payload = {
            "hook_event_name": event,
            "cwd": str(self.project),
            "session_id": "fixture-native",
            "turn_id": "fixture-turn",
            "prompt_id": "fixture-turn",
            "source": "startup",
            "prompt": "Explain this fixture",
            "tool_name": "Bash",
            "tool_input": {"command": "printf harmless"},
            **extra,
        }
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(self.catalog / "global-context-management/scripts/hook_runtime.py"),
                "--agent",
                host,
                "--hook",
                hook,
                "--plugin-root",
                str(self.catalog),
            ],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            env=self.environment,
            cwd=self.project,
            timeout=45,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.marker.exists())
        return json.loads(result.stdout)

    def test_generic_dispatched_hooks_ignore_unrelated_stale_sdlc_registration(
        self,
    ) -> None:
        for host in ("codex", "claude"):
            for hook, event in (
                ("session_start_context.py", "SessionStart"),
                ("user_prompt_context.py", "UserPromptSubmit"),
                ("project_specs_lifecycle.py", "UserPromptSubmit"),
                ("pre_tool_use_nebius_auth.py", "PreToolUse"),
                ("remediation_attempt_guard.py", "PreToolUse"),
            ):
                with self.subTest(host=host, hook=hook):
                    output = self.invoke(host, hook, event)
                    self.assertNotIn("runtime unavailable", json.dumps(output).lower())
                    self.assertIsNot(output.get("continue"), False, output)
                    with patch.dict(os.environ, self.environment):
                        runtime = plugin_runtime(self.catalog, host, hook)
                    self.assertFalse((runtime / "lib/sdlc_state.py").exists())
                    self.assertFalse((runtime / "stop_sdlc_continue.py").exists())
        self.assertFalse(any(self.catalog.glob("sdlc-*")))
        self.assertFalse(
            any(
                p.suffix in {".db", ".sqlite", ".sqlite3"} and not p.is_relative_to(self.catalog) for p in self.base.rglob("*")
            )
        )

    def test_required_auth_source_does_not_fall_back_to_a_previous_cache(self) -> None:
        hook = "pre_tool_use_nebius_auth.py"
        for host in ("codex", "claude"):
            self.assertIsNot(
                self.invoke(host, hook, "PreToolUse").get("continue"), False
            )
        source = self.catalog / "agent-nebius-auth-setup/assets/hooks" / hook
        source.unlink()  # Explicit destructive fixture control, never a live install.
        for host in ("codex", "claude"):
            with self.subTest(host=host):
                output = self.invoke(host, hook, "PreToolUse")
                self.assertIs(output.get("continue"), False)

    def test_auth_format_guard_remains_active_without_sdlc(self) -> None:
        for host in ("codex", "claude"):
            with self.subTest(host=host):
                output = self.invoke(
                    host,
                    "pre_tool_use_nebius_auth.py",
                    "PreToolUse",
                    tool_input={
                        "command": "printf harmless; CODEX_NEBIUS_PROJECT_ID=fixture nebius iam get-access-token"
                    },
                )
                self.assertEqual(
                    output["hookSpecificOutput"]["permissionDecision"], "deny"
                )
                self.assertIn(
                    "project selector",
                    output["hookSpecificOutput"]["permissionDecisionReason"],
                )

    def test_missing_dispatched_sdlc_owner_still_fails_closed(self) -> None:
        for host in ("codex", "claude"):
            output = self.invoke(host, "pre_tool_use_sdlc_policy.py", "PreToolUse")
            self.assertIs(output.get("continue"), False)

    def test_unregistered_hook_cannot_reuse_a_cached_owner_payload(self) -> None:
        for host in ("codex", "claude"):
            with self.subTest(host=host):
                self.invoke(host, "pre_tool_use_nebius_auth.py", "PreToolUse")
                manifest = self.catalog / f".{host}-plugin/plugin.json"
                value = json.loads(manifest.read_text())
                hooks = value["hooks"]["hooks"] if host == "codex" else value["hooks"]
                for event, entries in hooks.items():
                    hooks[event] = [
                        entry
                        for entry in entries
                        if not any(
                            "--hook pre_tool_use_nebius_auth.py " in handler["command"]
                            for handler in entry["hooks"]
                        )
                    ]
                manifest.write_text(json.dumps(value))
                output = self.invoke(host, "pre_tool_use_nebius_auth.py", "PreToolUse")
                self.assertIs(output.get("continue"), False)

    def test_existing_shared_stop_delegate_is_preserved_when_selected(self) -> None:
        shutil.copytree(
            ROOT / "worktree",
            self.catalog / "worktree",
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
        )
        for host in ("codex", "claude"):
            with self.subTest(host=host), patch.dict(os.environ, self.environment):
                runtime = plugin_runtime(
                    self.catalog, host, "stop_lifecycle_arbiter.py"
                )
                self.assertEqual(
                    (runtime / "stop_sdlc_continue.py").read_bytes(),
                    (
                        ROOT / "worktree/assets/hooks/stop_sdlc_continue.py"
                    ).read_bytes(),
                )
                self.assertTrue((runtime / "remediation_attempt_guard.py").is_file())

    def test_removed_optional_source_is_not_recovered_from_old_plugin_cache(
        self,
    ) -> None:
        shutil.copytree(
            ROOT / "worktree",
            self.catalog / "worktree",
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
        )
        cached = {}
        for host in ("codex", "claude"):
            with patch.dict(os.environ, self.environment):
                cached[host] = plugin_runtime(
                    self.catalog, host, "stop_lifecycle_arbiter.py"
                )
        # Model a separately authorized optional-package removal in this fixture.
        # This is not an installer uninstall/registration-cleanup claim.
        shutil.rmtree(self.catalog / "worktree/assets/hooks")
        for host in ("codex", "claude"):
            with self.subTest(host=host), patch.dict(os.environ, self.environment):
                with self.assertRaises(ValueError):
                    plugin_runtime(self.catalog, host, "stop_lifecycle_arbiter.py")
                self.assertTrue((cached[host] / "stop_sdlc_continue.py").is_file())
                self.assertIs(self.invoke(host, "stop_lifecycle_arbiter.py", "Stop").get("continue"), False)



if __name__ == "__main__":
    unittest.main()
