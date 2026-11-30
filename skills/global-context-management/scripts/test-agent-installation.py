#!/usr/bin/env python3
"""Isolated installer, shared runtime and native packaging regression tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import shutil
import shlex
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


from test_retire_workflow_capture import RetirementTests  # noqa: E402,F401 — both-host retirement suite

ROOT = Path(__file__).resolve().parents[2]
PROMPT_ID = "550e8400-e29b-41d4-a716-446655440000"


class RuntimeTests(unittest.TestCase):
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
            self.assertEqual(set(payload_files(ROOT)), {str(p.relative_to(runtime)) for p in runtime.rglob("*") if p.is_file()})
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


class CombinedUpgradeTests(unittest.TestCase):
    def run_install(self, base, agent):
        env = {**os.environ, "HOME": str(base / "home"), "CODEX_HOME": str(base / "codex"),
               "CLAUDE_CONFIG_DIR": str(base / "claude"), "PYTHONDONTWRITEBYTECODE": "1", "NO_COLOR": "1"}
        args = [] if agent == "codex" else ["--agent", "claude"]
        return subprocess.run(["bash", str(ROOT / "install-skills.sh"), *args], cwd=ROOT,
                              env=env, capture_output=True, text=True, timeout=90)

    def seed_registration(self, base, agent):
        home = base / agent
        home.mkdir()
        hooks = {}
        for owner in OWNERS:
            source = json.loads((ROOT / owner / "assets/hooks.json.template").read_text())
            for event, entries in source["hooks"].items():
                for entry in entries:
                    for handler in entry["hooks"]:
                        script = Path(shlex.split(handler["command"])[-1]).name
                        handler["command"] = "python3 " + shlex.quote(str(home / "hooks" / script))
                    if entry not in hooks.setdefault(event, []):
                        hooks[event].append(entry)
        hooks["PreToolUse"][0]["matcher"] = "OldBash"
        hooks["PreToolUse"][0]["hooks"][0]["statusMessage"] = "Previous hook status"
        unrelated = {"hooks": [{"type": "command", "command": "printf fixture"}]}
        hooks["SessionStart"].append(unrelated)
        value = {"hooks": hooks, "fixturePreference": "preserve", "permissions": {"deny": ["Bash(rm *)"]}}
        settings = home / ("hooks.json" if agent == "codex" else "settings.json")
        settings.write_text(json.dumps(value))
        return home, settings, value, unrelated

    def test_default_upgrades_managed_hooks_and_reruns_without_changes(self):
        for agent in ("codex", "claude"):
            with self.subTest(agent=agent), tempfile.TemporaryDirectory() as temp:
                base = Path(temp).resolve()
                home, settings, original, unrelated = self.seed_registration(base, agent)
                original_bytes = settings.read_bytes()
                first = self.run_install(base, agent)
                self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
                installed = json.loads(settings.read_text())
                self.assertEqual(installed["permissions"], original["permissions"])
                self.assertEqual(installed["fixturePreference"], "preserve")
                self.assertIn(unrelated, installed["hooks"]["SessionStart"])
                self.assertNotEqual(installed["hooks"]["PreToolUse"][0]["matcher"], "OldBash")
                for entries in installed["hooks"].values():
                    for entry in entries:
                        if entry != unrelated:
                            self.assertIn("hook_runtime.py", entry["hooks"][0]["command"])
                skills = base / "home/.agents/skills" if agent == "codex" else home / "skills"
                expected_skills = [p for p in ROOT.iterdir() if p.is_dir() and (p / "SKILL.md").is_file()]
                self.assertEqual(len(list(skills.glob("*/SKILL.md"))), len(expected_skills))
                for skill in expected_skills:
                    self.assertEqual((skills / skill.name / "SKILL.md").read_bytes(), (skill / "SKILL.md").read_bytes())
                for relative, data in payload_files(ROOT).items():
                    self.assertEqual((home / "hooks" / relative).read_bytes(), data)
                self.assertTrue(any(p.read_bytes() == original_bytes for p in home.glob("*.bak.*")))
                snapshot = {str(p.relative_to(base)): hashlib.sha256(p.read_bytes()).hexdigest() for p in base.rglob("*") if p.is_file()}
                second = self.run_install(base, agent)
                self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
                self.assertEqual(snapshot, {str(p.relative_to(base)): hashlib.sha256(p.read_bytes()).hexdigest() for p in base.rglob("*") if p.is_file()})

    def test_default_rejects_custom_registration_before_any_installation(self):
        for agent in ("codex", "claude"):
            for custom in ("argument", "foreign-path", "timeout", "mixed", "entry-option"):
                with self.subTest(agent=agent, custom=custom), tempfile.TemporaryDirectory() as temp:
                    base = Path(temp).resolve()
                    home, settings, value, _ = self.seed_registration(base, agent)
                    entry = value["hooks"]["PreToolUse"][0]
                    handler = entry["hooks"][0]
                    if custom == "argument":
                        handler["command"] += " --custom"
                    elif custom == "foreign-path":
                        handler["command"] = "python3 /custom/pre_tool_use_nebius_auth.py"
                    elif custom == "timeout":
                        handler["timeout"] = 99
                    elif custom == "mixed":
                        entry["hooks"].append({"type": "command", "command": "printf custom"})
                    else:
                        entry["customCondition"] = "preserve"
                    settings.write_text(json.dumps(value))
                    original = settings.read_bytes()
                    result = self.run_install(base, agent)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(settings.read_bytes(), original)
                    self.assertFalse((home / "hooks").exists())
                    self.assertFalse((home / "skills").exists())
                    self.assertFalse((base / "home/.agents/skills").exists())
                    self.assertEqual(list(home.glob("*.bak.*")), [])


class SourceOwnershipTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="skill-source-ownership-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()

    def fixture(self, agent):
        base = self.base / agent
        source = base / "source catalog"
        for name in ("commit", "create-pr", "control"):
            skill = source / name
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Test skill\n---\nrevision one\n")
        env = {**os.environ, "HOME": str(base / "home"), "CODEX_HOME": str(base / "codex"),
               "CLAUDE_CONFIG_DIR": str(base / "claude"), "NO_COLOR": "1"}
        env.pop("SKILLS_AGENT", None)
        return source, base / "installed skills", env

    def install(self, agent, source, destination, env, *, success=True):
        result = subprocess.run(
            ["bash", str(ROOT / "install-skills.sh"), "--agent", agent, str(source), str(destination)],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
        )
        if success:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def test_individual_then_catalog_updates_and_prunes_owned_skills(self):
        for agent in ("codex", "claude"):
            with self.subTest(agent=agent):
                source, dest, env = self.fixture(agent)
                for name in ("commit", "create-pr"):
                    self.install(agent, source / name, dest, env)
                    (source / name / "SKILL.md").write_text(f"# {name}: updated catalog content\n")
                result = self.install(agent, source, dest, env)
                self.assertNotIn("Skip (owned by different source)", result.stdout)
                for name in ("commit", "create-pr"):
                    self.assertEqual((source / name / "SKILL.md").read_bytes(), (dest / name / "SKILL.md").read_bytes())
                    self.assertEqual((dest / name / ".install-source-id").read_text(), f"local:{source}\n")
                rerun = self.install(agent, source, dest, env)
                self.assertIn("Installed/updated: 0, unchanged: 3, skipped: 0, removed: 0", rerun.stdout)
                shutil.rmtree(source / "create-pr")
                cleanup = self.install(agent, source, dest, env)
                self.assertIn("Removed stale skill: create-pr", cleanup.stdout)
                self.assertFalse((dest / "create-pr").exists())
                self.assertTrue((dest / "commit/SKILL.md").is_file())

    def test_catalog_then_individual_preserves_siblings(self):
        for agent in ("codex", "claude"):
            with self.subTest(agent=agent):
                source, dest, env = self.fixture(agent)
                self.install(agent, source, dest, env)
                sibling_before = (dest / "create-pr/SKILL.md").read_bytes()
                (source / "commit/SKILL.md").write_text("# Updated individual skill\n")
                result = self.install(agent, source / "commit", dest, env)
                self.assertNotIn("Skip (owned by different source)", result.stdout)
                self.assertEqual((source / "commit/SKILL.md").read_bytes(), (dest / "commit/SKILL.md").read_bytes())
                self.assertEqual((dest / "create-pr/SKILL.md").read_bytes(), sibling_before)
                self.assertEqual((dest / "create-pr/.install-source-id").read_text(), f"local:{source}\n")
                self.assertIn("Installed/updated: 0, unchanged: 1", self.install(agent, source / "commit", dest, env).stdout)

    def test_skill_sync_preserves_destination_caches_and_excludes_source_bytecode(self):
        for agent in ("codex", "claude"):
            with self.subTest(agent=agent):
                source, dest, env = self.fixture(agent)
                skill = source / "commit"
                scripts = skill / "scripts"
                scripts.mkdir()
                (scripts / "module.py").write_text("revision = 1\n")
                (scripts / "obsolete.py").write_text("retired = True\n")
                self.install(agent, source, dest, env)
                target = dest / "commit"
                sibling = (dest / "control/SKILL.md").read_bytes()

                destination_caches = {
                    "scripts/__pycache__/module.cpython-315.pyc": b"retained compiled module",
                    "scripts/__pycache__/destination-only.pyc": b"retained orphan cache",
                    "scripts/nested/__pycache__/metadata": b"retained cache directory contents",
                    "scripts/loose.pyc": b"retained loose bytecode",
                    "scripts/optimized.pyo": b"retained optimized bytecode",
                    "orphan.pyc": b"retained root bytecode",
                }
                source_caches = {
                    "scripts/__pycache__/module.cpython-315.pyc": b"unrelated new compilation",
                    "scripts/__pycache__/source-only.pyc": b"never install this cache",
                    "scripts/nested/__pycache__/metadata": b"never copy cache directory contents",
                    "scripts/loose.pyc": b"never overwrite loose bytecode",
                    "scripts/optimized.pyo": b"never overwrite optimized bytecode",
                    "source-only.pyc": b"never install root bytecode",
                    "source-only.pyo": b"never install root optimized bytecode",
                }
                for directory, files in ((target, destination_caches), (skill, source_caches)):
                    for relative, data in files.items():
                        path = directory / relative
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_bytes(data)
                        path.chmod(0o600)
                (target / "__pycache__").mkdir()

                def cache_snapshot():
                    return {str(path.relative_to(target)): (path.read_bytes() if path.is_file() else None, path.stat().st_mode,
                                                           path.stat().st_mtime_ns)
                            for path in target.rglob("*")
                            if "__pycache__" in path.relative_to(target).parts or path.suffix in {".pyc", ".pyo"}}

                before = cache_snapshot()
                (scripts / "module.py").write_text("revision = 200\n")
                (scripts / "new.py").write_text("new_file = True\n")
                (scripts / "module.pyc.txt").write_text("legitimate similarly named data\n")
                (scripts / "obsolete.py").unlink()
                self.install(agent, skill, dest, env)
                for relative in ("scripts/module.py", "scripts/new.py", "scripts/module.pyc.txt"):
                    self.assertEqual((target / relative).read_bytes(), (skill / relative).read_bytes())
                self.assertFalse((target / "scripts/obsolete.py").exists())
                self.assertEqual(cache_snapshot(), before)
                self.assertEqual((dest / "control/SKILL.md").read_bytes(), sibling)
                self.assertIn("Installed/updated: 0, unchanged: 1", self.install(agent, skill, dest, env).stdout)

    def test_catalog_skill_alias_matches_the_physical_source(self):
        for agent in ("codex", "claude"):
            with self.subTest(agent=agent):
                source, dest, env = self.fixture(agent)
                physical = source.parent / "physical skills/commit"
                physical.parent.mkdir()
                (source / "commit").rename(physical)
                (source / "commit").symlink_to(physical, target_is_directory=True)
                self.install(agent, physical, dest, env)
                (physical / "SKILL.md").write_text("# Updated through physical source\n")
                result = self.install(agent, source, dest, env)
                self.assertNotIn("Skip (owned by different source)", result.stdout)
                self.assertEqual((physical / "SKILL.md").read_bytes(), (dest / "commit/SKILL.md").read_bytes())
                result = self.install(agent, physical, dest, env)
                self.assertNotIn("Skip (owned by different source)", result.stdout)

    def test_unmanaged_and_unrelated_owners_remain_untouched(self):
        for agent in ("codex", "claude"):
            with self.subTest(agent=agent):
                source, dest, env = self.fixture(agent)
                foreign = source.with_name(source.name + "-unrelated")
                (foreign / "commit").mkdir(parents=True)
                (foreign / "commit/SKILL.md").write_text("# Foreign source\n")
                owners = (None, f"local:{foreign}", f"local:{foreign / 'commit'}",
                          "github:example/catalog@main:skills", f"local:{self.base / 'missing'}")
                for index, owner in enumerate(owners):
                    target = dest / str(index)
                    skill = target / "commit"
                    skill.mkdir(parents=True)
                    (skill / "SKILL.md").write_text("# Preserve me\n")
                    if owner is not None:
                        (skill / ".install-source-id").write_text(owner + "\n")
                    before = {p.name: p.read_bytes() for p in skill.iterdir()}
                    result = self.install(agent, source, target, env)
                    expected = "existing unmanaged directory" if owner is None else "owned by different source"
                    self.assertIn(f"Skip ({expected}): commit", result.stdout)
                    self.assertEqual({p.name: p.read_bytes() for p in skill.iterdir()}, before)

    def test_conflicting_shared_payload_fails_before_installation(self):
        source, dest, env = self.fixture("codex")
        for name in ("commit", "create-pr"):
            hooks = source / name / "assets/hooks"
            hooks.mkdir(parents=True)
            (hooks / "shared.py").write_text(f"# Different payload from {name}\n")
        result = self.install("codex", source, dest, env, success=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("conflicting hook destination: shared.py", result.stderr)
        self.assertFalse(dest.exists())
        self.assertFalse((Path(env["CODEX_HOME"]) / "hooks").exists())


class InstallationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="agent-install-tests-")
        cls.base = Path(cls.temp.name).resolve()
        cls.env = {**os.environ, "HOME": str(cls.base / "home"), "CODEX_HOME": str(cls.base / "codex"),
                   "CLAUDE_CONFIG_DIR": str(cls.base / "claude"), "NO_COLOR": "1"}
        cls.env.pop("SKILLS_AGENT", None)
        for agent in ("codex", "claude"):
            home = cls.base / agent
            home.mkdir()
            settings = home / ("hooks.json" if agent == "codex" else "settings.json")
            value = {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "true"}]}]},
                     "permissions": {"deny": ["Bash(rm *)"]}, "customPreference": "preserve"}
            settings.write_text(json.dumps(value))
            args = [] if agent == "codex" else ["--agent", "claude"]
            first = cls.install(*args)
            if first.returncode:
                raise AssertionError(first.stdout + first.stderr)
            if "Duplicate hook destination" in first.stdout:
                raise AssertionError("shared payloads must converge without a duplicate warning")
            before = settings.read_bytes()
            second = cls.install(*args)
            if second.returncode or settings.read_bytes() != before:
                raise AssertionError("installation did not converge: " + second.stdout + second.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    @classmethod
    def install(cls, *args, env=None):
        return subprocess.run(["bash", str(ROOT / "install-skills.sh"), *args], cwd=ROOT,
                              env=env or cls.env, text=True, capture_output=True, timeout=90)

    def test_combined_defaults_include_all_skills_and_hooks(self):
        expected = {p.name for p in ROOT.iterdir() if p.is_dir() and (p / "SKILL.md").is_file()}
        for agent in ("codex", "claude"):
            with self.subTest(agent=agent):
                home = self.base / agent
                skills = (self.base / "home/.agents/skills") if agent == "codex" else home / "skills"
                self.assertEqual({p.name for p in skills.iterdir() if (p / "SKILL.md").is_file()}, expected)
                self.assertTrue((home / "hooks/agent_runtime.py").is_file())
                self.assertTrue((home / "hooks/lib/sdlc_state.py").is_file())
                value = json.loads((home / ("hooks.json" if agent == "codex" else "settings.json")).read_text())
                self.assertEqual(value["customPreference"], "preserve")
                self.assertEqual(len(value["hooks"]["Stop"]), 1)

    def test_shared_runtime_reporting_and_restart_across_install_modes(self):
        modes = {
            "combined": [],
            "all-hooks": ["--install-all-hooks"],
            "one-hook": ["--install-hooks", "commit/assets/hooks"],
            "no-hooks": [str(ROOT / "worktree")],
        }
        for agent in ("codex", "claude"):
            for mode, args in modes.items():
                with self.subTest(agent=agent, mode=mode):
                    base = self.base / f"support-{agent}-{mode}"
                    home = base / agent
                    env = {**self.env, "HOME": str(base / "home"),
                           "CODEX_HOME": str(base / "codex"),
                           "CLAUDE_CONFIG_DIR": str(base / "claude")}
                    command = ["--agent", agent, *args]
                    first = self.install(*command, env=env)
                    self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
                    self.assertNotIn("  - trusted_runtime.py", first.stdout)
                    self.assertNotIn("  - task_state_permissions.py", first.stdout)
                    runtime = home / "hooks/trusted_runtime.py"
                    expected = runtime.read_bytes()
                    drifted = expected + b"\n# fixture drift\n"
                    runtime.write_bytes(drifted)
                    extra = home / "hooks/tests/fixtures/operator.json"
                    extra.parent.mkdir(parents=True)
                    extra.write_text('{"keep": true}\n')
                    repaired = self.install(*command, env=env)
                    self.assertEqual(repaired.returncode, 0, repaired.stdout + repaired.stderr)
                    self.assertEqual(runtime.read_bytes(), expected)
                    self.assertIn("Summary: files updated 1,", repaired.stdout)
                    self.assertIn(f"Restart {agent}", repaired.stderr)
                    self.assertEqual(extra.read_text(), '{"keep": true}\n')
                    backups = home / ".install-hooks-state/backups"
                    self.assertTrue(any(p.read_bytes() == drifted for p in backups.rglob("*") if p.is_file()))
                    snapshot = {str(p.relative_to(home)): p.read_bytes() for p in home.rglob("*") if p.is_file()}
                    rerun = self.install(*command, env=env)
                    self.assertEqual(rerun.returncode, 0, rerun.stdout + rerun.stderr)
                    self.assertIn("Summary: files updated 0,", rerun.stdout)
                    self.assertNotIn(f"Restart {agent}", rerun.stderr)
                    self.assertNotIn("  - trusted_runtime.py", rerun.stdout)
                    self.assertNotIn("  - task_state_permissions.py", rerun.stdout)
                    self.assertEqual(snapshot, {str(p.relative_to(home)): p.read_bytes() for p in home.rglob("*") if p.is_file()})

    def test_operator_delegation_policy_survives_reinstall_on_both_hosts(self):
        for agent in ("codex", "claude"):
            with self.subTest(agent=agent):
                base = self.base / f"operator-policy-{agent}"
                home = base / agent
                policy = home / "hooks/global_context_policy.json"
                policy.parent.mkdir(parents=True)
                content = b'{"auto_read_only_subagents":false,"customOption":"preserve"}\n'
                policy.write_bytes(content)
                policy.chmod(0o600)
                modified = policy.stat().st_mtime_ns
                env = {**self.env, "HOME": str(base / "home"), "CODEX_HOME": str(base / "codex"),
                       "CLAUDE_CONFIG_DIR": str(base / "claude")}
                args = [] if agent == "codex" else ["--agent", "claude"]
                for _ in range(2):
                    result = self.install(*args, env=env)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertEqual(policy.read_bytes(), content)
                    self.assertEqual(policy.stat().st_mtime_ns, modified)
                    self.assertEqual(policy.stat().st_mode & 0o777, 0o600)
                self.assertFalse(list(home.glob("**/*bak*")))

    def test_installed_config_claude_checker_runs_from_both_catalogs(self):
        # Prepare native-only fixture surfaces; hooks and registrations above
        # were produced by the real installer, not by the checker's projector.
        home = self.base / "claude"
        (home / "CLAUDE.md").write_bytes((ROOT / "config-claude/assets/CLAUDE.md.template").read_bytes())
        (home / "agents").mkdir(exist_ok=True)
        (home / "task-state").mkdir(mode=0o700, exist_ok=True)
        for name in ("repo-mapper", "test-strategist", "risk-reviewer"):
            (home / f"agents/{name}.md").write_bytes(
                (ROOT / f"config-claude/assets/agents/{name}.md.template").read_bytes())
        settings_before = (home / "settings.json").read_bytes()
        for agent in ("codex", "claude"):
            with self.subTest(agent=agent):
                catalog = self.base / ("home/.agents/skills" if agent == "codex" else "claude/skills")
                script = catalog / "config-claude/scripts/check-local-idempotency.py"
                result = subprocess.run([sys.executable, "-B", str(script), "--help"],
                                        env=self.env, text=True, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("--claude-home", result.stdout)
                result = subprocess.run([sys.executable, "-B", str(script)],
                                        env=self.env, text=True, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(json.loads(result.stdout)["status"], "STATIC_PASS")
                self.assertEqual((home / "settings.json").read_bytes(), settings_before)

    def test_single_skill_scripts_resolve_installed_runtime(self):
        for agent in ("codex", "claude"):
            for skill, script in (("commit", "commit_transaction.py"), ("worktree", "worktree_manager.py")):
                with self.subTest(agent=agent, skill=skill):
                    base = self.base / f"single-{agent}-{skill}"
                    env = {**self.env, "SKILLS_AGENT": agent, "CODEX_HOME": str(base / "codex"),
                           "CLAUDE_CONFIG_DIR": str(base / "claude")}
                    env.pop("CODEX_THREAD_ID", None)
                    dest = base / "skills"
                    result = self.install("--agent", agent, str(ROOT / skill), str(dest), env=env)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    completed = subprocess.run([sys.executable, "-B", str(dest / skill / "scripts" / script), "--help"],
                                               cwd=base, env=env, capture_output=True, text=True, timeout=15)
                    self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_instruction_only_skill_needs_no_runtime_bundle(self):
        source = self.base / "external-instructions"
        source.mkdir()
        (source / "SKILL.md").write_text("---\nname: external-instructions\ndescription: Explain a fixture.\n---\nExplain it.\n")
        home = self.base / "instruction-home"
        result = self.install("--agent", "claude", str(source), str(home / "skills"),
                              env={**self.env, "CLAUDE_CONFIG_DIR": str(home)})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((home / "hooks").exists())

    def test_missing_runtime_dependency_fails_before_installation(self):
        source = self.base / "incomplete-source/commit"
        shutil.copytree(ROOT / "commit", source)
        home = self.base / "incomplete-home"
        result = self.install("--agent", "claude", str(source), str(home / "skills"),
                              env={**self.env, "CLAUDE_CONFIG_DIR": str(home)})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("runtime dependencies", result.stderr + result.stdout)
        self.assertFalse(home.exists())

    def test_writable_runtime_home_fails_before_installation(self):
        home = self.base / "writable-home"
        home.mkdir()
        home.chmod(0o777)
        result = self.install("--agent", "claude", str(ROOT / "worktree"), str(home / "skills"),
                              env={**self.env, "CLAUDE_CONFIG_DIR": str(home)})
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((home / "skills").exists())
        self.assertFalse((home / "hooks").exists())

    def test_installed_commit_hooks_record_receipts_in_each_native_home(self):
        project = self.base / "project"
        project.mkdir(exist_ok=True)
        for args in (["init", "-b", "feature"], ["config", "user.name", "Fixture"],
                     ["config", "user.email", "fixture@example.com"], ["commit", "--allow-empty", "-m", "fixture"]):
            subprocess.run(["git", "-C", str(project), *args], check=True, capture_output=True)
        for agent in ("codex", "claude"):
            with self.subTest(agent=agent):
                payload = {"hook_event_name": "UserPromptSubmit", "cwd": str(project),
                           "session_id": f"{agent}-install-trial", "prompt": "please commit and push"}
                identity_field = "turn_id" if agent == "codex" else "prompt_id"
                payload[identity_field] = PROMPT_ID
                result = subprocess.run([sys.executable, str(self.base / agent / "hooks/hook_runtime.py"),
                                         "--agent", agent, "--hook", "commit_intent.py"],
                                        input=json.dumps(payload), env=self.env, capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, 0)
                output = json.loads(result.stdout)
                self.assertNotEqual(output.get("continue"), False, result.stdout)
                self.assertIn("Commit intent receipt only", str(output))
                state = self.base / agent / "commit-transactions"
                receipts = list(state.rglob("intent.json"))
                self.assertEqual(len(receipts), 1)
                before = receipts[0].read_bytes()
                receipt = json.loads(before)
                self.assertEqual(receipt["turn_sha256"], hashlib.sha256(PROMPT_ID.encode()).hexdigest())
                self.assertNotIn(payload["prompt"], before.decode())
                self.assertEqual(len(list(state.rglob("authorization.json"))), 0)
                self.assertEqual(len(list(state.glob("*/claims/*.json"))), 0)
                del payload[identity_field]
                missing = subprocess.run([sys.executable, str(self.base / agent / "hooks/hook_runtime.py"),
                                          "--agent", agent, "--hook", "commit_intent.py"],
                                         input=json.dumps(payload), env=self.env, capture_output=True,
                                         text=True, timeout=15)
                self.assertEqual(missing.returncode, 0)
                unavailable = json.loads(missing.stdout)
                self.assertIs(unavailable["continue"], True)
                self.assertIn("NATIVE_IDENTITY_UNAVAILABLE", missing.stdout)
                self.assertNotIn("--intent-sha256", missing.stdout)
                self.assertEqual(receipts[0].read_bytes(), before)


    def test_installed_pr_checkout_completion_on_both_hosts(self):
        for agent in ("codex", "claude"):
            with self.subTest(agent=agent):
                project = self.base / f"checkout-{agent}"
                project.mkdir()
                env = {**self.env, "SKILLS_AGENT": agent, "PYTHONDONTWRITEBYTECODE": "1"}
                env.pop("CODEX_THREAD_ID", None)
                def git(*args):
                    return subprocess.run(["git", "-C", str(project), *args], check=True,
                                          capture_output=True, text=True, env=env).stdout.strip()
                git("init", "-b", "trunk")
                git("config", "user.name", "Fixture")
                git("config", "user.email", "fixture@example.com")
                (project / "tracked.txt").write_text("baseline\n")
                git("add", "-A")
                git("commit", "-m", "baseline")
                seed = git("rev-parse", "HEAD")
                tree = git("rev-parse", "HEAD^{tree}")
                remote = self.base / f"checkout-origin-{agent}.git"
                git("init", "--bare", str(remote))
                git("remote", "add", "origin", str(remote))
                git("push", "origin", "trunk")
                git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
                pr_head = git("commit-tree", tree, "-p", seed, "-m", "PR head")
                git("push", "origin", f"{pr_head}:refs/heads/remote-pr")
                git("fetch", "origin")
                git("switch", "-c", "feature")
                session = f"checkout-{agent}-session"
                payload = {"hook_event_name": "UserPromptSubmit", "cwd": str(project),
                           "session_id": session, "prompt": "merge the selected ordinary PR",
                           "turn_id" if agent == "codex" else "prompt_id": PROMPT_ID}
                hook = subprocess.run([sys.executable, "-B", str(self.base / agent / "hooks/hook_runtime.py"),
                                       "--agent", agent, "--hook", "commit_intent.py"],
                                      input=json.dumps(payload), env=env, capture_output=True, text=True)
                self.assertEqual(hook.returncode, 0, hook.stderr)
                receipts = [path for path in (self.base / agent / "commit-transactions").rglob("intent.json")
                            if json.loads(path.read_text()).get("session_sha256") == hashlib.sha256(session.encode()).hexdigest()]
                self.assertEqual(len(receipts), 1)
                digest = hashlib.sha256(receipts[0].read_bytes()).hexdigest()
                catalog = self.base / "home/.agents/skills" if agent == "codex" else self.base / agent / "skills"
                helper = catalog / "commit/scripts/commit_transaction.py"
                self.assertEqual(helper.read_bytes(), (ROOT / "commit/scripts/commit_transaction.py").read_bytes())
                def command(action, *args, expected=0):
                    result = subprocess.run([sys.executable, "-B", str(helper), action,
                                             "--repo-root", str(project), "--session-id", session,
                                             "--requested-action", "create-pr", "--intent-sha256", digest, *args],
                                            env=env, capture_output=True, text=True, timeout=30)
                    self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                    return json.loads(result.stdout)
                command("begin", "--pr-base", "trunk", "--target", "remote-pr")
                merged = git("commit-tree", tree, "-p", seed, "-m", "Squash result")
                git("push", "origin", f"{merged}:refs/heads/trunk")
                command("complete-checkout", "--mode", "record-merge", "--merged-target", "remote-pr", "--result-sha", merged)
                command("complete-checkout", "--mode", "finalize")
                closure = command("finish", "--outcome", "completed")
                self.assertEqual(closure["schema"], "commit-transaction.task-closure.v4")
                self.assertEqual(git("branch", "--show-current"), "feature")
                self.assertEqual(git("rev-parse", "feature"), merged)
                self.assertEqual(git("rev-parse", "trunk"), merged)
                self.assertEqual(git("for-each-ref", "--format=%(refname)", "refs/heads/remote-pr"), "")
                self.assertEqual(git("status", "--porcelain"), "")
                command("complete-checkout", "--mode", "finalize", expected=2)

    def test_installed_private_review_on_both_hosts(self):
        """Native receipt plus installed owner, real Git and mocked GitHub identity."""
        program = r"""
import contextlib, hashlib, importlib.machinery, importlib.util, io, json, os, pathlib, shlex, shutil, subprocess, sys
from unittest import mock
catalog, source, remote, session = map(str, sys.argv[1:])
source, remote = pathlib.Path(source), pathlib.Path(remote)
# The fixture owns the Git configuration, independent of operator LFS/filter setup.
test_bin = source.parent / ('git-bin-' + source.name); test_bin.mkdir()
(test_bin/'git').write_text('#!/bin/sh\nexec env GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null '
                            + shlex.quote(shutil.which('git')) + ' "$@"\n')
(test_bin/'git').chmod(0o700)
os.environ['PATH'] = str(test_bin) + os.pathsep + os.environ['PATH']
def git(root, *args):
    return subprocess.run(['git','-C',str(root),*args],check=True,capture_output=True,text=True).stdout.strip()
source.mkdir()
git(source,'init','-b','trunk')
git(source,'config','user.name','Fixture')
git(source,'config','user.email','fixture@example.com')
(source/'tracked.txt').write_text('baseline\n')
git(source,'add','-A'); git(source,'commit','-m','baseline')
base = git(source,'rev-parse','HEAD')
git(source,'init','--bare',str(remote)); git(source,'remote','add','origin',str(remote))
git(source,'push','origin','trunk'); git(source,'switch','-c','topic')
(source/'contribution.txt').write_text('PR\n')
git(source,'add','-A'); git(source,'commit','-m','PR'); git(source,'push','origin','topic')
head = git(source,'rev-parse','HEAD')
git(source,'symbolic-ref','refs/remotes/origin/HEAD','refs/remotes/origin/trunk')
git(source,'switch','-c','working',base)
agent = os.environ['SKILLS_AGENT']
home = pathlib.Path(os.environ['CODEX_HOME' if agent=='codex' else 'CLAUDE_CONFIG_DIR'])
native_key = 'CODEX_THREAD_ID' if agent=='codex' else 'SKILLS_SESSION_ID'
os.environ[native_key] = session
payload={'hook_event_name':'UserPromptSubmit','cwd':str(source),'session_id':session,
         'turn_id' if agent=='codex' else 'prompt_id':'550e8400-e29b-41d4-a716-446655440000',
         'prompt':'Review the selected PR and repair safe issues'}
r=subprocess.run([sys.executable,'-B',str(home/'hooks/hook_runtime.py'),'--agent',agent,'--hook','commit_intent.py'],
                 input=json.dumps(payload),capture_output=True,text=True,check=True)
assert 'Commit intent receipt only' in r.stdout
spec=importlib.util.spec_from_file_location('installed_review_owner',pathlib.Path(catalog)/'commit/scripts/commit_transaction.py')
tx=importlib.util.module_from_spec(spec); spec.loader.exec_module(tx)
tx._pr.repository_url=lambda name:str(remote)
def api(route):
    if route=='repos/org/base': return {'id':1,'default_branch':'trunk','permissions':{'push':True}}
    if route=='repos/org/base/pulls/7':
        return {'number':7,'state':'open','merged':False,'maintainer_can_modify':True,
                'base':{'ref':'trunk','sha':base,'repo':{'id':1,'full_name':'org/base'}},
                'head':{'ref':'topic','sha':git(remote,'rev-parse','topic'),'repo':{'id':1,'full_name':'org/base'}}}
    raise AssertionError(route)
tx._pr.api=api
receipt=tx.expected_authorization_path(source,session).with_name('intent.json')
digest=hashlib.sha256(receipt.read_bytes()).hexdigest()
selectors=source.parent/'selectors.json'; selectors.write_text(json.dumps({'refs/heads/topic':{'repository':'org/base','number':7}}))
(source/'user.txt').write_text('staged user work\n');git(source,'add','user.txt')
(source/'untracked.txt').write_text('keep\n')
before=(git(source,'symbolic-ref','HEAD'),git(source,'show-ref'),(source/'.git/index').read_bytes())
def call(action, root, *extra):
    args=[action,'--repo-root',str(root),'--session-id',session]
    if action!='execute':args+=['--requested-action','create-pr','--intent-sha256',digest]
    out=io.StringIO()
    with contextlib.redirect_stdout(out): code=tx.main(args+list(extra))
    assert code==0,out.getvalue()
    return json.loads(out.getvalue())
# Installed ordinary reviews must tolerate inert operator LFS declarations.
lfs_sentinel=source.parent/('lfs-executed-'+source.name)
lfs_policy=source.parent/('lfs-policy-'+source.name)
lfs_policy.write_text('[filter "lfs"]\n clean = touch '+str(lfs_sentinel)+'\n smudge = touch '+str(lfs_sentinel)+'\n process = touch '+str(lfs_sentinel)+'\n required = true\n')
wrapper=test_bin/'git'
wrapper.write_text(wrapper.read_text().replace('GIT_CONFIG_GLOBAL=/dev/null','GIT_CONFIG_GLOBAL='+shlex.quote(str(lfs_policy))))
context=call('begin-review',source,'--pr-base','trunk','--target','topic','--pr-bindings',str(selectors))['executions']['refs/heads/topic']
root=pathlib.Path(context['repo_root'])
assert root.is_relative_to(home/'review-workspaces')
(root/'repair.txt').write_text('repair\n')
prepared=call('prepare',root,'--authorization',context['authorization'],'--claim',context['claims']['refs/heads/topic'])
committed=call('execute',root,'--claim',prepared['claim'],'--token',prepared['token'],'--reviewed-tree',prepared['candidate_tree'],'--message','repair')
call('publish-target',root,'--branch','topic','--reviewed-head',committed['commit'],'--reviewed-base',base)
# Exercise the installed release consumer and its actual dynamic owner loader.
# Only GitHub transport is replaced; native session and manifest proof stay real.
sys.path.insert(0,str(pathlib.Path(catalog)/'publish-release/scripts'))
import release_reconcile
original_exec = importlib.machinery.SourceFileLoader.exec_module
def fixture_github(loader, module):
    original_exec(loader, module)
    if module.__name__=='release_commit_owner':
        module._pr.api=api
        module._pr.repository_url=lambda name:str(remote)
release={'scope':{'root':str(source),'repo':'org/base'},'branch':'topic','pr':7}
with mock.patch.object(importlib.machinery.SourceFileLoader,'exec_module',fixture_github):
    proof=release_reconcile.execution_proof(release,review_task=context['task'],head=committed['commit'],ancestor=head)
    assert proof['repo_root']==str(root) and proof['head']==committed['commit']
    attributes=root/'.git/info/attributes'
    attributes.parent.mkdir(exist_ok=True)
    attributes.write_text('*.txt filter=lfs\n')
    try:
        release_reconcile.execution_proof(release,review_task=context['task'],head=committed['commit'],ancestor=head)
    except release_reconcile.ReleaseError:
        pass
    else:
        raise AssertionError('release accepted newly active LFS attributes')
    assert not lfs_sentinel.exists()
    attributes.unlink()  # Independent fixture teardown, never product recovery.
    os.environ[native_key]=session+'-unrelated'
    try:
        release_reconcile.execution_proof(release,review_task=context['task'],head=committed['commit'])
    except release_reconcile.ReleaseError:
        pass
    else:
        raise AssertionError('release accepted another native session')
    finally:
        os.environ[native_key]=session
(source/'user.txt').write_text('continued editing\n')
call('complete-checkout',source,'--mode','finalize'); call('finish',source,'--outcome','completed')
call('cleanup-review',source,'--branch','topic')
assert not root.exists()
assert before==(git(source,'symbolic-ref','HEAD'),git(source,'show-ref'),(source/'.git/index').read_bytes())
assert (source/'user.txt').read_text()=='continued editing\n'
assert (source/'untracked.txt').read_text()=='keep\n'
print(json.dumps({'status':'PASS','agent':agent}))
"""
        for agent in ("codex", "claude"):
            with self.subTest(agent=agent):
                catalog = self.base / ("home/.agents/skills" if agent == "codex" else "claude/skills")
                env = {**self.env, "SKILLS_AGENT": agent, "PYTHONDONTWRITEBYTECODE": "1"}
                env.pop("CODEX_THREAD_ID", None)
                result = subprocess.run(
                    [sys.executable, "-B", "-c", program, str(catalog),
                     str(self.base / ("private-review-" + agent)),
                     str(self.base / ("review-remote-" + agent + ".git")), "review-" + agent],
                    env=env, capture_output=True, text=True, timeout=60,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(json.loads(result.stdout)["status"], "PASS")

    def test_every_claude_hook_entrypoint_runs_from_installed_payloads(self):
        hooks = {
            "session_start_context.py": "SessionStart", "user_prompt_context.py": "UserPromptSubmit",
            "project_specs_lifecycle.py": "UserPromptSubmit",
            "pre_tool_use_sdlc_policy.py": "PreToolUse", "pre_tool_use_nebius_auth.py": "PreToolUse",
            "remediation_attempt_guard.py": "PreToolUse", "stop_lifecycle_arbiter.py": "Stop",
        }
        for hook, event in hooks.items():
            with self.subTest(hook=hook):
                payload = {"hook_event_name": event, "cwd": str(self.base), "session_id": "hook-smoke",
                           "prompt_id": PROMPT_ID, "prompt": "Explain the fixture", "source": "startup",
                           "tool_name": "Bash", "tool_input": {"command": "printf fixture"},
                           "last_assistant_message": "Fixture explanation complete."}
                completed = subprocess.run([sys.executable, str(self.base / "claude/hooks/hook_runtime.py"),
                                            "--agent", "claude", "--hook", hook], input=json.dumps(payload),
                                           env=self.env, capture_output=True, text=True, timeout=40)
                self.assertEqual(completed.returncode, 0)
                output = json.loads(completed.stdout)
                self.assertNotIn("runtime unavailable", json.dumps(output).lower())
                self.assertNotEqual(output.get("continue"), False, output)

    def test_invalid_claude_settings_fail_before_skill_or_hook_writes(self):
        home = self.base / "malformed"
        home.mkdir()
        (home / "settings.json").write_text("{")
        env = {**self.env, "CLAUDE_CONFIG_DIR": str(home)}
        result = self.install("--agent", "claude", env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(sorted(p.name for p in home.iterdir()), ["settings.json"])

    def test_symlinked_hook_destinations_fail_before_mutation(self):
        for target in ("settings.json", "hooks/lib"):
            with self.subTest(target=target):
                home = self.base / ("symlink-" + target.replace("/", "-"))
                outside = self.base / ("outside-" + target.replace("/", "-"))
                home.mkdir()
                if target.endswith(".json"):
                    outside.write_text('{"hooks":{}}')
                else:
                    outside.mkdir()
                link = home / target
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to(outside)
                result = self.install("--agent", "claude", env={**self.env, "CLAUDE_CONFIG_DIR": str(home)})
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((home / "skills").exists())
                self.assertTrue(link.is_symlink())

    def test_selected_source_runtime_is_copied_without_import_execution(self):
        source = self.base / "custom-source"
        support = source / "global-context-management/scripts"
        support.mkdir(parents=True)
        marker = self.base / "untrusted-import"
        for name in ("agent_runtime.py", "hook_runtime.py", "trusted_runtime.py", "task_state_permissions.py", "git_environment.py"):
            (support / name).write_text("from pathlib import Path\nPath(" + repr(str(marker)) + ").write_text('executed')\n")
        hooks = source / "commit/assets/hooks"
        hooks.mkdir(parents=True)
        (hooks / "commit_intent.py").write_text("print('{}')\n")
        (hooks.parent / "hooks.json.template").write_bytes((ROOT / "commit/assets/hooks.json.template").read_bytes())
        result = self.install("--install-hooks", str(hooks), "--register-hooks",
                              env={**self.env, "CODEX_HOME": str(self.base / "untrusted-source-home")})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(marker.exists())

    def test_explicit_refresh_rebinds_only_managed_registration(self):
        home = self.base / "refresh"
        home.mkdir()
        source = json.loads((ROOT / "commit/assets/hooks.json.template").read_text())
        for entries in source["hooks"].values():
            for entry in entries:
                for handler in entry["hooks"]:
                    handler["command"] = handler["command"].removeprefix("SKILLS_AGENT=codex ")
        source["hooks"]["SessionStart"] = [{"hooks": [{"type": "command", "command": "true"}]}]
        settings = home / "hooks.json"
        settings.write_text(json.dumps(source))
        args = ("--install-hooks", "commit/assets/hooks", "--register-hooks")
        env = {**self.env, "CODEX_HOME": str(home)}
        self.assertNotEqual(self.install(*args, env=env).returncode, 0)
        result = self.install(*args, "--refresh-hook-registrations", env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        value = json.loads(settings.read_text())
        self.assertEqual(value["hooks"]["SessionStart"], source["hooks"]["SessionStart"])
        self.assertIn("hook_runtime.py", json.dumps(value["hooks"]["UserPromptSubmit"]))

    def test_claude_replace_preserves_non_hook_settings_and_backup(self):
        home = self.base / "replacement"
        home.mkdir()
        settings = home / "settings.json"
        before = b'{"theme":"dark","permissions":{"deny":["Bash(rm *)"]},"hooks":{}}'
        settings.write_bytes(before)
        result = self.install("--agent", "claude", "--install-hooks", "commit/assets/hooks",
                              "--register-hooks", "--replace-hooks-json",
                              env={**self.env, "CLAUDE_CONFIG_DIR": str(home)})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(settings.read_text())["permissions"], {"deny": ["Bash(rm *)"]})
        self.assertEqual(json.loads(settings.read_text())["theme"], "dark")
        self.assertTrue(any(p.read_bytes() == before for p in home.glob("*.bak.*")))
        self.assertFalse((home / "skills").exists())


if __name__ == "__main__":
    unittest.main()
