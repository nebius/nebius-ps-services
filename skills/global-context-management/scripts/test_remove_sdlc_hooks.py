"""Explicit SDLC removal in disposable homes, never a live installation."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import remove_sdlc_hooks
from remove_sdlc_hooks import PAYLOADS, remove

ROOT = Path(__file__).resolve().parents[2]
CORE = (
    "implement",
    "global-context-management",
    "maintain-project-specs",
    "align",
    "code-review",
    "apply-security",
    "linter",
)
OWNERS = (
    "agent-nebius-auth-setup",
    "commit",
    "config-codex",
    "worktree",
    "troubleshoot",
)


class RemoveSdlcHooksTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="remove-sdlc-fixture-")
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()

    def test_real_install_remove_and_registered_events_for_both_hosts(self):
        source = self.base / "source"
        source.mkdir()
        shutil.copyfile(ROOT / "install-skills.sh", source / "install-skills.sh")
        for skill in (*CORE, *OWNERS):
            shutil.copytree(
                ROOT / skill,
                source / skill,
                ignore=shutil.ignore_patterns(
                    "__pycache__",
                    "*.pyc",
                    "*.pyo",
                    ".mypy_cache",
                    ".ruff_cache",
                    ".pytest_cache",
                ),
            )
        project = self.base / "project"
        project.mkdir()
        poison = self.base / "ambient"
        poison.mkdir()
        marker = self.base / "sqlite-imported"
        (poison / "sqlite3.py").write_text(
            f"from pathlib import Path\nPath({str(marker)!r}).touch()\nraise RuntimeError('SQLite imported')\n"
        )
        homes = {}
        for host in ("codex", "claude"):
            home = self.base / host
            env = {
                **os.environ,
                "HOME": str(home),
                "CODEX_HOME": str(home),
                "CLAUDE_CONFIG_DIR": str(home),
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONPATH": str(poison),
                "NO_COLOR": "1",
            }
            command = ["bash", str(source / "install-skills.sh"), "--agent", host]
            for skill in (*CORE, *OWNERS):
                command.extend(("--skill", skill))
            command.extend((str(source), str(home / "skills")))
            result = subprocess.run(
                command, env=env, capture_output=True, text=True, timeout=90
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            homes[host] = (home, env)
        # The requested future deletion is confined to this task-owned fixture.
        # Installed payload/provenance, not source fallback, must support removal.
        self.assertFalse(any(source.glob("sdlc-*")))
        for host, (home, env) in homes.items():
            with self.subTest(host=host):
                settings = home / ("hooks.json" if host == "codex" else "settings.json")
                target = home / "skills/sdlc-start"
                target.mkdir()
                (target / "SKILL.md").write_text("---\nname: sdlc-start\n---\n")
                (target / ".install-source-id").write_text("local:" + str(source) + "\n")
                retained = home / "local-workflows/retained.json"
                retained.parent.mkdir()
                retained.write_text('{"profile":"implement","status":"blocked"}')
                retained_bytes = retained.read_bytes()
                before = json.loads(settings.read_text())
                preserved = {
                    path: path.read_bytes()
                    for path in (home / "hooks").rglob("*")
                    if path.is_file()
                }
                command = [
                    "bash",
                    str(source / "install-skills.sh"),
                    "--agent",
                    host,
                    "--remove-skill",
                    "sdlc-start",
                    str(home / "skills"),
                ]
                result = subprocess.run(
                    command, env=env, capture_output=True, text=True, timeout=30
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertFalse(any((home / "skills").glob("sdlc-*")))
                for name in PAYLOADS:
                    self.assertTrue((home / "hooks" / name).exists())
                for path, data in preserved.items():
                    self.assertEqual(path.read_bytes(), data, str(path))
                after = json.loads(settings.read_text())
                self.assertEqual(before, after)
                self.assertEqual(retained.read_bytes(), retained_bytes)
                for event, entries in after["hooks"].items():
                    for entry in entries:
                        self.assertIn(entry, before["hooks"][event])
                        for handler in entry["hooks"]:
                            payload = {
                                "hook_event_name": event,
                                "cwd": str(project),
                                "session_id": "fixture-native",
                                "prompt_id": "fixture-turn",
                                "turn_id": "fixture-turn",
                                "source": "startup",
                                "prompt": "Explain this fixture",
                                "tool_name": "Bash",
                                "tool_input": {"command": "printf harmless"},
                                "last_assistant_message": "Fixture complete.",
                            }
                            observed = subprocess.run(
                                ["bash", "-c", handler["command"]],
                                input=json.dumps(payload),
                                env=env,
                                cwd=project,
                                capture_output=True,
                                text=True,
                                timeout=40,
                            )
                            self.assertEqual(observed.returncode, 0, observed.stderr)
                            output = (
                                json.loads(observed.stdout)
                                if observed.stdout.strip()
                                else {}
                            )
                            self.assertIsNot(output.get("continue"), False, output)
                            self.assertNotIn(
                                "runtime unavailable", json.dumps(output).lower()
                            )
                auth = home / "hooks/hook_runtime.py"
                denied = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        str(auth),
                        "--agent",
                        host,
                        "--hook",
                        "pre_tool_use_nebius_auth.py",
                    ],
                    input=json.dumps(
                        {
                            "hook_event_name": "PreToolUse",
                            "cwd": str(project),
                            "session_id": "fixture-native",
                            "tool_name": "Bash",
                            "tool_input": {
                                "command": "printf harmless; CODEX_NEBIUS_PROJECT_ID=fixture nebius iam get-access-token"
                            },
                        }
                    ),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=40,
                )
                self.assertEqual(
                    json.loads(denied.stdout)["hookSpecificOutput"][
                        "permissionDecision"
                    ],
                    "deny",
                )
                self.assertFalse(marker.exists())
                self.assertFalse(
                    any(
                        path.suffix in {".db", ".sqlite", ".sqlite3"}
                        for path in home.rglob("*")
                    )
                )
                repeat = subprocess.run(
                    command, env=env, capture_output=True, text=True, timeout=30
                )
                self.assertEqual(repeat.returncode, 0, repeat.stdout + repeat.stderr)

    def fixture(self, label="fixture", host="codex"):
        home = self.base / label
        source = self.base / "source"
        destination = home / "skills"
        target = destination / "sdlc-start"
        target.mkdir(parents=True)
        (target / ".install-source-id").write_text("local:" + str(source) + "\n")
        (target / "SKILL.md").write_text("---\nname: sdlc-start\n---\n")
        hooks = home / "hooks"
        hooks.mkdir()
        state = home / ".install-hooks-state"
        state.mkdir()
        rows = []
        for name in PAYLOADS:
            path = hooks / name
            path.write_text("# exact owned fixture\n")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            rows.append(
                "\t".join(
                    (
                        name,
                        "local:" + str(source / "sdlc-start/assets/hooks"),
                        name,
                        digest,
                        digest,
                    )
                )
            )
        (state / "hook-files.tsv").write_text("\n".join(rows) + "\n")
        settings = home / ("hooks.json" if host == "codex" else "settings.json")
        settings.write_text(
            json.dumps(
                {
                    "hooks": {
                        "PreToolUse": [
                            {
                                "matcher": "Bash|apply_patch|Edit|Write|mcp__.*|Skill",
                                "hooks": [
                                    {
                                        "type": "command",
                                        "command": f"python3 {hooks}/hook_runtime.py --agent {host} --hook pre_tool_use_sdlc_policy.py",
                                        "timeout": 30,
                                    }
                                ],
                            }
                        ]
                    }
                }
            )
        )
        return home, source, destination, settings

    def test_shared_hooks_and_retained_state_survive_skill_removal(self):
        for host in ("codex", "claude"):
            with self.subTest(host=host):
                home, source, destination, _ = self.fixture(host, host)
                owner = source / "worktree"
                owner.mkdir(parents=True, exist_ok=True)
                (owner / "SKILL.md").write_text("---\nname: worktree\n---\n")
                for name in PAYLOADS:
                    payload = owner / "assets/hooks" / name
                    payload.parent.mkdir(parents=True, exist_ok=True)
                    payload.write_bytes((home / "hooks" / name).read_bytes())
                state = home / "local-workflows/retained.json"
                state.parent.mkdir()
                state.write_text('{"profile":"implement","status":"blocked"}')
                before = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
                result = remove(home, source, destination, host)
                self.assertEqual(result["removed_payloads"], [])
                self.assertEqual(set(result["preserved_shared_payloads"]), PAYLOADS)
                self.assertEqual(
                    before, {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
                )

    def test_any_retained_authority_refuses_before_effects(self):
        for state in ("sdlc-runs", "implement", "local-workflows"):
            with self.subTest(state=state):
                home, source, destination, _ = self.fixture(state)
                retained = home / state
                retained.mkdir()
                (retained / "unknown-or-migrated.json").write_text(
                    '{"status":"migrated"}'
                )
                before = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
                with self.assertRaisesRegex(ValueError, "existing owner's retirement"):
                    remove(home, source, destination, "codex")
                self.assertEqual(
                    before, {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
                )

    def test_missing_tampered_and_mixed_proof_refuse_before_effects(self):
        for case in ("missing", "tampered", "mixed", "foreign", "symlink"):
            with self.subTest(case=case):
                home, source, destination, settings = self.fixture(case)
                if case == "missing":
                    (home / ".install-hooks-state/hook-files.tsv").unlink()
                elif case == "tampered":
                    (home / "hooks/stop_sdlc_continue.py").write_text("# changed\n")
                elif case == "mixed":
                    value = json.loads(settings.read_text())
                    value["hooks"]["PreToolUse"][0]["hooks"].append(
                        {"type": "command", "command": "printf preserve"}
                    )
                    settings.write_text(json.dumps(value))
                elif case == "foreign":
                    (destination / "sdlc-start/.install-source-id").write_text(
                        "foreign:source\n"
                    )
                else:
                    path = home / "hooks/pre_tool_use_sdlc_policy.py"
                    path.rename(home / "original")
                    path.symlink_to(home / "original")
                before = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
                with self.assertRaises((ValueError, OSError)):
                    remove(home, source, destination, "codex")
                self.assertEqual(
                    before, {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
                )

    def test_interrupted_removal_reconciles_exact_absent_payload_rows(self):
        for cut in ("after-first-unlink", "before-provenance-write"):
            with self.subTest(cut=cut):
                home, source, destination, settings = self.fixture(cut)
                provenance = home / ".install-hooks-state/hook-files.tsv"
                original_provenance = provenance.read_bytes()
                original_unlink = Path.unlink
                original_atomic = remove_sdlc_hooks.atomic
                count = 0

                def unlink(path, *args, **kwargs):
                    nonlocal count
                    if path.parent == home / "hooks" and path.name in PAYLOADS:
                        count += 1
                        if cut == "after-first-unlink" and count == 2:
                            raise OSError("fixture interruption after one real unlink")
                    return original_unlink(path, *args, **kwargs)

                def atomic(path, data, expected):
                    if cut == "before-provenance-write" and path == provenance:
                        raise OSError(
                            "fixture interruption before provenance publication"
                        )
                    return original_atomic(path, data, expected)

                with (
                    patch.object(Path, "unlink", unlink),
                    patch.object(remove_sdlc_hooks, "atomic", atomic),
                ):
                    with self.assertRaisesRegex(OSError, "fixture interruption"):
                        remove(home, source, destination, "codex")
                self.assertEqual(provenance.read_bytes(), original_provenance)
                self.assertEqual(
                    json.loads(settings.read_text())["hooks"]["PreToolUse"], []
                )
                absent = {
                    name for name in PAYLOADS if not (home / "hooks" / name).exists()
                }
                self.assertEqual(len(absent), 1 if cut == "after-first-unlink" else 3)
                result = remove(home, source, destination, "codex")
                self.assertEqual(set(result["reconciled_absent_payloads"]), absent)
                self.assertFalse(
                    any((home / "hooks" / name).exists() for name in PAYLOADS)
                )
                self.assertEqual(provenance.read_text(), "")
                self.assertEqual(
                    remove(home, source, destination, "codex")["removed_payloads"], []
                )

    def test_changed_payload_after_settings_publication_is_preserved(self):
        home, source, destination, settings = self.fixture()
        provenance = home / ".install-hooks-state/hook-files.tsv"
        before = provenance.read_bytes()
        payload = home / "hooks/pre_tool_use_sdlc_policy.py"
        original_atomic = remove_sdlc_hooks.atomic

        def publish_then_change(path, data, expected):
            original_atomic(path, data, expected)
            if path == settings:
                payload.write_text("# concurrent owner's replacement\n")

        with patch.object(remove_sdlc_hooks, "atomic", publish_then_change):
            with self.assertRaisesRegex(
                ValueError, "preimage changed before payload unlink"
            ):
                remove(home, source, destination, "codex")
        self.assertEqual(payload.read_text(), "# concurrent owner's replacement\n")
        self.assertEqual(provenance.read_bytes(), before)
        self.assertTrue(all((home / "hooks" / name).exists() for name in PAYLOADS))
        with self.assertRaisesRegex(ValueError, "payload changed"):
            remove(home, source, destination, "codex")


if __name__ == "__main__":
    unittest.main()
