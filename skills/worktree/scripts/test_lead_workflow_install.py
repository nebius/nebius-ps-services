"""Complete lead hook installation in disposable Codex and Claude homes.

No real agent home, workflow database, product or native worker is used. Hook
payloads run only against a disposable unregistered project; they never execute
the harmless tool request supplied as input.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_local_workflow_install import (
    INSTALLER,
    LEAD_CLOSURE,
    REQUIRED,
    SKILLS,
)


class LeadWorkflowInstallTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="lead-install-source-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def write(self, relative: str, content: str = "# fixture\n") -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def complete(self) -> None:
        for name in REQUIRED:
            self.write(name, (SKILLS / name).read_text())
        for name in LEAD_CLOSURE:
            self.write(f"{name}/SKILL.md", (SKILLS / name / "SKILL.md").read_text())

    def test_scoped_support_upgrade_rejects_incomplete_retained_hook_before_writes(
        self,
    ):
        self.assert_incomplete_upgrade_rejected(hook_only=False)

    def test_single_hook_upgrade_rejects_incomplete_retained_hook_before_writes(self):
        self.assert_incomplete_upgrade_rejected(hook_only=True)

    def assert_incomplete_upgrade_rejected(self, *, hook_only):
        shutil.copytree(
            SKILLS / "global-context-management",
            self.root / "global-context-management",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        for host, settings_name in (
            ("codex", "hooks.json"),
            ("claude", "settings.json"),
        ):
            with self.subTest(host=host):
                home = self.root / f"incomplete-{host}"
                hooks = home / "hooks"
                (hooks / "lib").mkdir(parents=True)
                (hooks / "pre_tool_use_sdlc_policy.py").write_text(
                    "_load_skill_support('sdlc-hook-state', __file__, 'worktree/assets/hooks/pre_tool_use_sdlc_policy.py')\n"
                )
                for name in ("__init__.py", "sdlc_state.py", "sdlc_policy.py"):
                    (hooks / "lib" / name).write_text("# retained fixture\n")
                (hooks / "trusted_runtime.py").write_text("# previous runtime\n")
                (home / settings_name).write_text(
                    json.dumps(
                        {
                            "hooks": {
                                "PreToolUse": [
                                    {
                                        "hooks": [
                                            {
                                                "type": "command",
                                                "command": "retained-hook",
                                            }
                                        ]
                                    }
                                ]
                            }
                        }
                    )
                )
                before = {
                    str(p.relative_to(home)): p.read_bytes()
                    for p in home.rglob("*")
                    if p.is_file()
                }
                command = [
                    "bash",
                    str(INSTALLER),
                    "--agent",
                    host,
                ]
                command += (
                    ["--install-hooks", str(SKILLS / "config-codex/assets/hooks")]
                    if hook_only
                    else [
                        "--skill",
                        "global-context-management",
                        str(self.root),
                        str(home / "skills"),
                    ]
                )
                result = subprocess.run(
                    command,
                    env={
                        **os.environ,
                        "HOME": str(home),
                        "CODEX_HOME": str(home),
                        "CLAUDE_CONFIG_DIR": str(home),
                        "PYTHONDONTWRITEBYTECODE": "1",
                    },
                    cwd=self.root,
                    capture_output=True,
                    text=True,
                    timeout=45,
                    check=False,
                )
                self.assertNotEqual(
                    result.returncode,
                    0,
                    "Incomplete shared support must be rejected before installation",
                )
                self.assertIn(
                    "local_workflow_context.py", result.stdout + result.stderr
                )
                self.assertEqual(
                    before,
                    {
                        str(p.relative_to(home)): p.read_bytes()
                        for p in home.rglob("*")
                        if p.is_file()
                    },
                )

    def test_scoped_implement_keeps_sdlc_and_never_runs_capture_retirement(
        self,
    ) -> None:
        self.complete()
        shutil.copytree(
            SKILLS / "implement-test",
            self.root / "implement-test",
            ignore=shutil.ignore_patterns(
                "__pycache__", "*.pyc", "*.pyo", ".mypy_cache"
            ),
        )
        support = self.root / "global-context-management/scripts"
        for name in (
            "agent_runtime.py",
            "hook_runtime.py",
            "trusted_runtime.py",
            "task_state_permissions.py",
            "git_environment.py",
        ):
            shutil.copyfile(
                SKILLS / "global-context-management/scripts" / name, support / name
            )
        shutil.copytree(
            SKILLS / "maintain-project-specs/assets",
            self.root / "maintain-project-specs/assets",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        marker = self.root / "retirement-was-invoked"
        (support / "retire_workflow_capture.py").write_text(
            f"from pathlib import Path\nPath({str(marker)!r}).touch()\nraise SystemExit(91)\n"
        )
        # Ordinary Implement has no source-side SDLC or retired runner closure.
        self.assertFalse(any(self.root.glob("sdlc-*")))
        for relative in (
            "implement/references/lead-workflow.md",
            "implement/references/objective-contract.md",
        ):
            self.assertFalse((self.root / relative).exists())
        for host, settings_name in (
            ("codex", "hooks.json"),
            ("claude", "settings.json"),
        ):
            with self.subTest(host=host):
                home = self.root / f"preserve-{host}"
                destination = home / "skills"
                retained = destination / "sdlc-start"
                retained.mkdir(parents=True)
                (retained / "SKILL.md").write_text(
                    "---\nname: sdlc-start\n---\n# Retained historical fixture\n"
                )
                (retained / ".install-source-id").write_text(f"local:{self.root}\n")
                hooks = home / "hooks"
                hooks.mkdir()
                (hooks / "pre_tool_use_sdlc_policy.py").write_text(
                    "# Retained historical hook bytes; not executed by this fixture.\n"
                )
                original = {
                    path: (path.read_bytes(), path.stat().st_mode)
                    for root in (retained, hooks)
                    for path in root.rglob("*")
                    if path.is_file()
                }
                settings = home / settings_name
                old_entry = {
                    "matcher": "Skill",
                    "hooks": [
                        {
                            "type": "command",
                            "command": f"python3 {hooks}/hook_runtime.py --agent {host} --hook pre_tool_use_sdlc_policy.py",
                        }
                    ],
                }
                settings.write_text(json.dumps({"hooks": {"PreToolUse": [old_entry]}}))
                environment = {
                    **os.environ,
                    "HOME": str(home),
                    "CODEX_HOME": str(home),
                    "CLAUDE_CONFIG_DIR": str(home),
                    "PYTHONDONTWRITEBYTECODE": "1",
                }
                command = ["bash", str(INSTALLER), "--agent", host]
                for skill in (*LEAD_CLOSURE, "implement-test"):
                    command.extend(("--skill", skill))
                command.extend((str(self.root), str(destination)))
                for _ in range(2):
                    result = subprocess.run(
                        command,
                        env=environment,
                        cwd=self.root,
                        capture_output=True,
                        text=True,
                        timeout=45,
                        check=False,
                    )
                    self.assertEqual(
                        result.returncode, 0, result.stdout + result.stderr
                    )
                    self.assertFalse(marker.exists())
                    for path, expected in original.items():
                        self.assertEqual(
                            (path.read_bytes(), path.stat().st_mode),
                            expected,
                            str(path),
                        )
                    self.assertIn(
                        old_entry,
                        json.loads(settings.read_text())["hooks"]["PreToolUse"],
                    )
                self.assertEqual(
                    (destination / REQUIRED[0]).read_bytes(),
                    (self.root / REQUIRED[0]).read_bytes(),
                )
                verifier = "implement-test/scripts/verify_implement.py"
                self.assertEqual(
                    (destination / verifier).read_bytes(),
                    (self.root / verifier).read_bytes(),
                )
                self.assertFalse((destination / "worktree").exists())
                self.assertFalse(
                    any(
                        path.suffix in {".db", ".sqlite", ".sqlite3"}
                        for path in home.rglob("*")
                    )
                )

    def test_scoped_lead_and_complete_hook_bundle_need_no_sqlite_for_both_hosts(
        self,
    ) -> None:
        self.complete()
        shutil.copytree(
            SKILLS / "worktree",
            self.root / "worktree",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
        )
        support = "global-context-management/scripts"
        for name in (
            "agent_runtime.py",
            "hook_runtime.py",
            "trusted_runtime.py",
            "task_state_permissions.py",
            "git_environment.py",
        ):
            self.write(f"{support}/{name}", (SKILLS / support / name).read_text())
        hook_source = self.root / "worktree/assets/hooks"
        blocker = self.write(
            "no-sqlite/sqlite3.py",
            "raise RuntimeError('SQLite must not be imported')\n",
        ).parent
        project = self.root / "unregistered-project"
        project.mkdir()
        selection = (*LEAD_CLOSURE, "worktree")
        for host, settings_name in (
            ("codex", "hooks.json"),
            ("claude", "settings.json"),
        ):
            with self.subTest(host=host):
                home = self.root / f"{host}-home"
                destination = home / "skills"
                destination.mkdir(parents=True)
                unmanaged = destination / "other"
                unmanaged.mkdir()
                (unmanaged / "SKILL.md").write_text("# Preserve unrelated skill\n")
                settings = home / settings_name
                settings.write_text(json.dumps({"fixturePolicy": "preserved"}))
                environment = {
                    **os.environ,
                    "CODEX_HOME": str(home),
                    "CLAUDE_CONFIG_DIR": str(home),
                    "NO_COLOR": "1",
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "PYTHONPATH": str(blocker),
                }
                command = ["bash", str(INSTALLER), "--agent", host]
                for skill in selection:
                    command.extend(("--skill", skill))
                command.extend((str(self.root), str(destination)))
                result = subprocess.run(
                    command,
                    env=environment,
                    cwd=self.root,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(
                    {
                        path.name
                        for path in destination.iterdir()
                        if (path / "SKILL.md").is_file()
                    },
                    {*selection, "other"},
                )
                for relative in (
                    *REQUIRED,
                    "worktree/SKILL.md",
                ):
                    self.assertEqual(
                        (destination / relative).read_bytes(),
                        (self.root / relative).read_bytes(),
                    )
                self.assertEqual(
                    (unmanaged / "SKILL.md").read_text(), "# Preserve unrelated skill\n"
                )
                self.assertTrue((destination / "worktree").exists())
                self.assertFalse((destination / "implement-test").exists())
                registered = json.loads(settings.read_text())
                self.assertEqual(registered["fixturePolicy"], "preserved")
                handler = registered["hooks"]["SessionStart"][0]["hooks"][0]
                self.assertIn("--agent " + host, handler["command"])
                self.assertIn(
                    "--hook session_start_local_workflow.py", handler["command"]
                )
                self.assertEqual(
                    (home / "hooks/session_start_local_workflow.py").read_bytes(),
                    (
                        self.root
                        / "worktree/assets/hooks/session_start_local_workflow.py"
                    ).read_bytes(),
                )
                for source_file in hook_source.rglob("*.py"):
                    self.assertEqual(
                        (
                            home / "hooks" / source_file.relative_to(hook_source)
                        ).read_bytes(),
                        source_file.read_bytes(),
                    )
                hook_environment = {**environment, "SKILLS_AGENT": host}
                hook_environment.pop("CODEX_THREAD_ID", None)
                hook_environment.pop("SKILLS_SESSION_ID", None)
                if host == "codex":
                    hook_environment["CODEX_THREAD_ID"] = "fixture-native"
                # Execute the actual installed local classifier without starting
                # a workflow or importing its SQLite runtime.
                shell_probe = "\n".join((
                    "import runpy, sys",
                    "from pathlib import Path",
                    "from types import SimpleNamespace",
                    "hook = runpy.run_path(sys.argv[1])",
                    "check = hook['_local_shell_reason']",
                    "context = SimpleNamespace(role='lead')",
                    "assert check(context, sys.argv[3], Path(sys.argv[2]), primary_lead=True) is None",
                    "assert check(context, sys.argv[3] + 'sudo touch x', Path(sys.argv[2]), primary_lead=True)",
                ))
                prose = "python3 - <<'PY'\ntext = '''A fixture's note\nwithout effects.'''\nprint(text)\nPY\n"
                probe = subprocess.run(
                    ["python3", "-B", "-c", shell_probe,
                     str(home / "hooks/pre_tool_use_sdlc_policy.py"), str(project), prose],
                    env=hook_environment, cwd=project, capture_output=True,
                    text=True, timeout=15, check=False,
                )
                self.assertEqual(probe.returncode, 0, probe.stdout + probe.stderr)
                for event, tool_name, tool_input in (
                    ("PreToolUse", "Bash", {"command": "printf harmless"}),
                    ("PreToolUse", "Skill", {"skill": "implement"}),
                    ("Stop", "", {}),
                ):
                    for entry in registered["hooks"][event]:
                        for hook in entry["hooks"]:
                            with self.subTest(
                                host=host,
                                event=event,
                                tool=tool_name,
                                hook=hook["command"],
                            ):
                                observed = subprocess.run(
                                    ["bash", "-c", hook["command"]],
                                    input=json.dumps(
                                        {
                                            "hook_event_name": event,
                                            "cwd": str(project),
                                            "session_id": "fixture-native",
                                            "prompt_id": "550e8400-e29b-41d4-a716-446655440000",
                                            "tool_name": tool_name,
                                            "tool_input": tool_input,
                                        }
                                    ),
                                    env=hook_environment,
                                    cwd=project,
                                    capture_output=True,
                                    text=True,
                                    timeout=15,
                                    check=False,
                                )
                                self.assertEqual(
                                    observed.returncode, 0, observed.stderr
                                )
                                decision = json.loads(observed.stdout)
                                self.assertIsNot(
                                    decision.get("continue"), False, decision
                                )
                                self.assertNotEqual(
                                    decision.get("decision"), "block", decision
                                )
                                self.assertNotEqual(
                                    decision.get("hookSpecificOutput", {}).get(
                                        "permissionDecision"
                                    ),
                                    "deny",
                                    decision,
                                )
                before = {
                    path.relative_to(home): path.read_bytes()
                    for path in home.rglob("*")
                    if path.is_file()
                }
                repeated = subprocess.run(
                    command,
                    env=environment,
                    cwd=self.root,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                self.assertEqual(
                    repeated.returncode, 0, repeated.stdout + repeated.stderr
                )
                self.assertEqual(
                    before,
                    {
                        path.relative_to(home): path.read_bytes()
                        for path in home.rglob("*")
                        if path.is_file()
                    },
                )
                self.assertFalse(
                    any(
                        path.suffix in {".db", ".sqlite", ".sqlite3"}
                        for path in home.rglob("*")
                    )
                )


if __name__ == "__main__":
    unittest.main()
