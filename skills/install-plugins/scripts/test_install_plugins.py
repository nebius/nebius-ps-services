"""Offline lifecycle and recoverable migration tests in disposable homes."""
from __future__ import annotations

import hashlib
from contextlib import chdir
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from dataclasses import replace
from types import SimpleNamespace

import install_plugins as installer
import plugin_migration
import plugin_shutdown as shutdown
from plugin_migration import Migration, recover_pending, source_owned
from plugin_native import InstallError, Native, fingerprint, remote_source


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data) if isinstance(data, dict) else data)
    path.chmod(0o600)
    return path


def marketplace(root, agent, *, market="fixture-market", names=("one", "two")):
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    entries = []
    for name in names:
        package = root / name
        write(package / "chosen/SKILL.md", "---\nname: chosen\ndescription: Fixture.\n---\n")
        value = {"name": name, "version": "1.0.0", "skills": ["./chosen"], "hooks": {},
                 "mcpServers": {"fixture": {"command": "unavailable-fixture-executable"}}}
        write(package / f".{agent}-plugin/plugin.json", value)
        source = {"source": "local", "path": "./" + name} if agent == "codex" else "./" + name
        entries.append({"name": name, "source": source})
    write(root / (".agents/plugins/marketplace.json" if agent == "codex" else ".claude-plugin/marketplace.json"),
          {"name": market, "plugins": entries})
    return root


class FakeNative:
    def __init__(self, base, agent="codex"):
        self.agent = agent
        self.home = base / agent
        self.env = {"HOME": str(base / "user"), "PATH": os.environ["PATH"]}
        self.rows, self.sources, self.effects = [], [], []
        self.root = None
        self.fail = None

    def installed(self, marketplace=None):
        return [dict(row) for row in self.rows
                if marketplace is None or row["id"].split("@")[1] == marketplace]

    def marketplaces(self):
        return list(self.sources)

    def add_marketplace(self, source, ref=None):
        self.effects.append(("marketplace", source, ref))
        root = Path(source) if Path(source).is_absolute() else self.root
        data = installer.catalog(root, self.agent)
        self.root = root
        self.sources = [{"name": data["name"], "path": str(root),
                         "marketplaceSource": {"sourceType": "local", "source": str(root)}}]
        return data["name"], root

    def install(self, plugin_id, *, refresh=False):
        if refresh and self.agent == "claude":
            self.remove(plugin_id)
        self.effects.append(("install", plugin_id))
        if self.fail == plugin_id:
            raise InstallError("FIXTURE_FAILURE", "Selected fixture failure")
        name, market = plugin_id.split("@")
        target = self.home / "plugins/cache" / market / name / "1.0.0"
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(self.root / name, target)
        self.rows = [r for r in self.rows if r["id"] != plugin_id]
        self.rows.append({"id": plugin_id, "enabled": True, "scope": "user", "version": "1.0.0", "installPath": str(target)})
        return target

    def remove(self, plugin_id):
        self.effects.append(("remove", plugin_id))
        self.rows = [r for r in self.rows if r["id"] != plugin_id]

    def call(self, *args):
        self.effects.append(args)
        return {}

    def hooks(self, plugin_id, root, count, *, enable=False, expected_digest=None):
        if enable:
            self.effects.append(("hooks", plugin_id))
        return {"hook_completion": "complete" if enable else "observed",
                "hook_trust": "trusted" if count else "not_required"}


class ApplicationStateTests(unittest.TestCase):
    """An untrusted checkout cannot opt itself into application execution."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.native = FakeNative(self.base)
        self.root = marketplace(self.base / "trusted project", "codex")
        self.target = self.root / "one"
        self.policy = self.native.home / "plugins/install-plugins/applications/one@fixture-market.json"
        self.config = self.native.home / "config.toml"
        self.declaration = {"schema": 1, "server": "fixture"}
        write(self.policy, {**self.declaration, "plugin": "one@fixture-market"})
        write(self.target / "plugin-state.json", self.declaration)
        write(self.config, '[projects.' + json.dumps(str(self.root)) + ']\ntrust_level="trusted"\n')
        self.script = self.target / "scripts/plugin_state.py"
        self.trace = self.base / "trace"
        write(self.script, f"""
import json, sys, os
from pathlib import Path
phase = sys.argv[1]
installed = 'cache' in Path(__file__).parts
assert installed == (phase == 'apply')
assert 'UNRELATED_SECRET' not in os.environ
with open({str(self.trace)!r}, 'a') as f: f.write(phase + '\\n')
print(json.dumps(dict(status='required' if phase=='preflight' else 'upgraded',previous=1,expected=2)))
""")
        self.native.env["UNRELATED_SECRET"] = "never-forward"

    def invoke(self, *args):
        parsed = installer.parser().parse_args(args or ["--local", str(self.root)])
        return installer.run(parsed, self.native)["results"][0]

    def test_local_install_unchanged_update_check_and_remove(self):
        for args, expected in (((), "installed"), ((), "unchanged")):
            report = self.invoke(*args)
            self.assertEqual(report["status"], expected)
            self.assertEqual(report["application_state"], {"status": "upgraded", "previous": 1, "expected": 2})
        self.native.rows = self.native.rows[:1]
        self.assertEqual(self.invoke("--update", "one@fixture-market")["application_state"]["status"], "upgraded")
        self.invoke("--check", "one@fixture-market")
        self.invoke("--remove", "one@fixture-market")
        self.assertEqual(self.trace.read_text(), "preflight\napply\n" * 3)

    def test_no_inherited_project_trust_or_manifest_commands(self):
        write(self.config, '[projects.' + json.dumps(str(self.base)) + ']\ntrust_level="trusted"\n')
        self.assertEqual(self.invoke()["application_state"]["status"], "not_authorized")
        write(self.config, '[projects.' + json.dumps(str(self.root)) + ']\ntrust_level="trusted"\n')
        self.policy.unlink()
        self.assertEqual(self.invoke()["application_state"]["status"], "not_authorized")
        write(self.policy, {**self.declaration, "plugin": "one@fixture-market"})
        write(self.target / "plugin-state.json", {**self.declaration, "command": "unapproved"})
        self.assertEqual(self.invoke()["status"], "failed")
        self.assertFalse(self.trace.exists())

    def test_remote_selection_cannot_inherit_local_permission(self):
        self.native.root = self.root
        result = self.invoke("--remote", "org/demo", "--all")
        self.assertNotIn("application_state", result)
        self.assertFalse(self.trace.exists())

    def test_busy_preflight_preserves_previous_install_and_siblings(self):
        write(self.script, """import sys
print('{"status":"busy"}')
sys.exit(1)
""")
        result = self.invoke()
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["code"], "APPLICATION_BUSY")
        self.assertNotIn(("install", "one@fixture-market"), self.native.effects)
        self.assertIn(("install", "two@fixture-market"), self.native.effects)

    def test_incomplete_apply_retains_package_and_suppresses_child_output(self):
        write(self.script, """import sys
print('{"status":"required","previous":1,"expected":2}' if sys.argv[1]=='preflight' else 'private-marker')
""")
        result = self.invoke()
        self.assertEqual(result["status"], "installed")
        self.assertEqual(result["application_state"]["status"], "incomplete")
        self.assertNotIn("private-marker", str(result))

    def test_trust_is_exact_and_declaration_is_required(self):
        write(self.config, '[projects.' + json.dumps(str(self.root)) + ']\ntrust_level="untrusted"\n')
        self.assertEqual(self.invoke()["application_state"]["status"], "not_authorized")
        write(self.config, '[projects.' + json.dumps(str(self.root)) + ']\ntrust_level="trusted"\n')
        (self.target / "plugin-state.json").unlink()
        self.assertNotIn("application_state", self.invoke())
        self.assertFalse(self.trace.exists())

    def test_scope_denial_precedes_application_execution(self):
        self.invoke()
        self.trace.unlink()
        with self.assertRaisesRegex(InstallError, "other plugins"):
            self.invoke("--update", "one@fixture-market")
        self.assertFalse(self.trace.exists())

    def test_ambiguous_application_metadata_cannot_authorize_execution(self):
        for path in (self.policy, self.target / "plugin-state.json"):
            with self.subTest(path=path):
                original = path.read_text()
                write(path, '{"server":"other",' + original[1:])
                self.assertEqual(self.invoke()["code"], "APPLICATION_TRUST")
                self.assertFalse(self.trace.exists())
                write(path, original)

    def test_conflicting_status_in_reply_blocks_replacement(self):
        write(self.script, """print('{"status":"busy","status":"required","previous":1,"expected":2}')""")
        self.assertEqual(self.invoke()["code"], "APPLICATION_UNVERIFIED")
        self.assertNotIn(("install", "one@fixture-market"), self.native.effects)

    def test_wrong_identity_and_oversized_reply_fail_closed(self):
        write(self.policy, {**self.declaration, "plugin": "ONE@fixture-market"})
        self.assertEqual(self.invoke()["code"], "APPLICATION_TRUST")
        self.assertFalse(self.trace.exists())
        write(self.policy, {**self.declaration, "plugin": "one@fixture-market"})
        write(self.script, "print('private-marker' * 2500)")
        result = self.invoke()
        self.assertEqual(result["code"], "APPLICATION_UNVERIFIED")
        self.assertNotIn("private-marker", str(result))

    def test_postinstall_requires_fresh_trust_and_verified_bytes(self):
        original = self.native.install
        def change(plugin_id, **kwargs):
            path = original(plugin_id, **kwargs)
            self.config.unlink(missing_ok=True)
            return path
        self.native.install = change
        self.assertEqual(self.invoke()["application_state"]["status"], "incomplete")
        self.assertEqual(self.trace.read_text(), "preflight\n")


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="native-plugin-test-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()

    def args(self, *values):
        return installer.parser().parse_args(values)

    def source_installer(self, root):
        scripts = root / "skills/install-plugins/scripts"
        for module in Path(__file__).parent.glob("*.py"):
            if not module.name.startswith("test_"):
                write(scripts / module.name, module.read_text())
        return scripts / "install_plugins.py"

    def test_snapshot_default_local_uses_caller_repo_and_reports_terminal_continuation(self):
        for agent in ("codex", "claude"):
            with self.subTest(agent=agent):
                base = self.base / agent
                root = marketplace(base / "source ' $ ` ;", agent,
                                   market="nebius-ps-services", names=("skills",))
                helper = self.source_installer(root)
                # The executing helper is outside the selected repository.
                launcher = self.source_installer(base / "installed copy")
                home = base / "user ' $ ` ;"
                agent_home = base / "host ' $ ` ;"
                copies = home / ".agents/skills" if agent == "codex" else agent_home / "skills"
                copied = write(copies / "chosen/SKILL.md", "preserve copied runtime")
                write(copies / "chosen/.install-source-id", "local:" + str(root / "skills"))
                ps = write(base / "bin/ps", f"#!{sys.executable}\nimport sys\nprint('12345 {agent}' + ('' if sys.argv[-1] == 'pid=,comm=' else ' --secret=do-not-print'))\n")
                ps.chmod(0o700)
                nested = root / "nested/work"
                nested.mkdir(parents=True)
                key = "CODEX_HOME" if agent == "codex" else "CLAUDE_CONFIG_DIR"
                env = {**os.environ, "HOME": str(home), key: str(agent_home),
                       "PATH": str(ps.parent) + os.pathsep + os.environ["PATH"]}
                env.pop("INSTALL_PLUGINS_SNAPSHOT", None)
                result = subprocess.run([sys.executable, "-B", str(launcher), "--agent", agent],
                                        cwd=nested, env=env, text=True, capture_output=True, timeout=20)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertTrue(result.stdout.strip(), result.stderr)
                output = json.loads(result.stdout)
                self.assertEqual(output["code"], "QUIESCENCE_REQUIRED", output)
                details = output["details"]
                self.assertEqual(details["blockers"], [{"pid": 12345, "reason": "native_host"}])
                tokens = shlex.split(details["continuation"]["command"])
                self.assertEqual(tokens, ["env", "HOME=" + str(home), key + "=" + str(agent_home),
                                          sys.executable, "-B", str(helper), "--local", str(root), "--agent", agent])
                self.assertNotIn("do-not-print", result.stdout)
                self.assertNotIn(str(launcher), details["continuation"]["command"])
                self.assertEqual(copied.read_text(), "preserve copied runtime")
                self.assertFalse((agent_home / "plugins/cache").exists())
                self.assertFalse((agent_home / "plugins/install-plugins/backups").exists())

    def test_explicit_local_handoff_survives_recovery_and_batch_refusals(self):
        native = FakeNative(self.base)
        root = marketplace(self.base / "source", "codex", market="nebius-ps-services", names=("skills",))
        helper = self.source_installer(root)
        args = self.args("--local", str(root), "--agent", "codex")
        error = InstallError("QUIESCENCE_REQUIRED", "Fixture refusal", details={"blockers": [{"pid": 42, "reason": "copied_runtime"}]})
        with patch.object(installer, "recover_pending", side_effect=error):
            with self.assertRaises(InstallError) as raised:
                installer.run(args, native)
        self.assertIn(str(helper), shlex.split(raised.exception.details["continuation"]["command"]))
        self.assertEqual(native.effects, [])
        with patch.object(Migration, "inspect", side_effect=[False, error]):
            output = installer.run(args, native)
        failed = output["results"][0]
        self.assertEqual(failed["code"], "QUIESCENCE_REQUIRED")
        self.assertEqual(failed["details"]["blockers"], error.details["blockers"])
        self.assertIn(str(helper), shlex.split(failed["details"]["continuation"]["command"]))
        self.assertEqual([effect[0] for effect in native.effects], ["marketplace"])

    def test_handoff_unavailable_for_missing_unsafe_or_remote_source(self):
        native = FakeNative(self.base)
        root = marketplace(self.base / "source", "codex", market="nebius-ps-services", names=("skills",))
        error = InstallError("QUIESCENCE_REQUIRED", "Fixture refusal")
        args = self.args("--local", str(root))
        self.assertEqual(installer.failure_details(error, args, native)["continuation"]["kind"], "unavailable")
        helper = self.source_installer(root)
        helper.unlink()
        helper.symlink_to(Path(__file__).parent / "install_plugins.py")
        continuation = installer.failure_details(error, args, native)["continuation"]
        self.assertEqual(continuation["kind"], "unavailable")
        self.assertNotIn("command", continuation)
        args = self.args("--remote", "owner/repo", "--plugin", "skills", "--ref", "chosen")
        continuation = installer.failure_details(error, args, native)["continuation"]
        self.assertEqual(continuation["kind"], "unavailable")
        self.assertNotIn("command", continuation)

    def test_clean_home_skips_quiescence_even_with_native_session(self):
        native = FakeNative(self.base)
        root = marketplace(self.base / "source", "codex", market="nebius-ps-services", names=("skills",))
        with patch.object(Migration, "quiet", side_effect=AssertionError("Clean home checked quiescence")):
            output = installer.run(self.args("--local", str(root)), native)
        self.assertEqual(output["results"][0]["status"], "installed")

    def test_native_refresh_preserves_independent_frozen_inputs(self):
        native = FakeNative(self.base)
        root = marketplace(self.base / "source", "codex", names=("one",))
        args = self.args("--local", str(root), "--agent", "codex")
        installer.run(args, native)
        pinned = (
            write(root / "shared-source/helper.py", "source_revision = 1\n"),
            write(self.base / "trial/private-env/package.py", "private_revision = 1\n"),
            write(self.base / "trial/frozen-plan.json", {"criterion": "unchanged"}),
        )
        before = {path: (path.read_bytes(), path.stat().st_mode) for path in pinned}
        write(root / "one/chosen/new.txt", "reviewed plugin correction")
        native.effects.clear()
        with (
            patch.dict(os.environ, {"CODEX_THREAD_ID": "active-native-fixture"}),
            patch.object(Migration, "quiet", side_effect=AssertionError("Unrelated work forced quiescence")),
        ):
            output = installer.run(args, native)
        self.assertEqual(output["results"][0]["status"], "installed")
        target = Path(native.rows[0]["installPath"]) / "chosen/new.txt"
        self.assertEqual(target.read_text(), "reviewed plugin correction")
        self.assertEqual({path: (path.read_bytes(), path.stat().st_mode) for path in pinned}, before)
        self.assertIn(("install", "one@fixture-market"), native.effects)
        self.assertFalse(any(effect[0] in {"remove", "hooks"} for effect in native.effects))

    def test_quiescence_reports_bounded_sanitized_matches_and_keeps_parent(self):
        copied_path = self.base / "copied/install-plugins"
        lines = [f"{os.getpid()} codex --secret=hidden", "999 /usr/bin/other --secret=hidden",
                 f"998 python3 {copied_path}/scripts/install_plugins.py --secret=hidden"]
        lines.extend(f"{1000+i} /usr/bin/codex --secret=hidden" for i in range(25))
        names = [f"{os.getpid()} codex", "999 /usr/bin/other", "998 python3"]
        names.extend(f"{1000+i} /usr/bin/codex" for i in range(25))

        def probe(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 0, "\n".join(names if argv[-1] == "pid=,comm=" else lines))

        with patch.object(plugin_migration.subprocess, "run", side_effect=probe):
            with self.assertRaises(InstallError) as raised:
                plugin_migration.require_quiescence("codex", [copied_path])
        details = raised.exception.details
        self.assertEqual(details["blocker_count"], 26)
        self.assertTrue(details["blockers_truncated"])
        self.assertEqual(len(details["blockers"]), 20)
        self.assertEqual(details["blockers"][0], {"pid": 998, "reason": "copied_runtime"})
        self.assertEqual(details["detection"], "conservative_process_match")
        self.assertNotIn("hidden", json.dumps(details))
        self.assertNotIn(str(copied_path), json.dumps(details))
        self.assertTrue(all(set(row) == {"pid", "reason"} for row in details["blockers"]))

    def test_auxiliary_executables_under_codex_space_path_are_not_hosts(self):
        paths = ["/Applications/ChatGPT.app/Frameworks/Codex Framework/Helpers/browser_crashpad_handler",
                 "/Applications/ChatGPT.app/Frameworks/Codex Framework/Helpers/Codex (Renderer)",
                 "/Users/example/Codex Computer Use.app/Contents/MacOS/SkyComputerUseService"]
        executable_rows = "\n".join(f"{1000+i} {path}" for i, path in enumerate(paths))
        argument_rows = "\n".join(f"{1000+i} {path} --secret=hidden" for i, path in enumerate(paths))

        def probe(argv, **kwargs):
            value = executable_rows if argv[-1] == "pid=,comm=" else argument_rows
            return subprocess.CompletedProcess(argv, 0, value)

        with patch.object(plugin_migration.subprocess, "run", side_effect=probe):
            plugin_migration.require_quiescence("codex")

    def test_true_hosts_with_space_paths_and_copied_parent_survive_process_churn(self):
        for agent in ("codex", "claude"):
            names = f"101 /opt/Host Folder/{agent}\n102 python3\n104 /opt/Host Folder/{agent}-app-server\n105 python3"
            args = "102 python3 /copied/runtime/helper.py\n103 python3 /copied/runtime/worker.py\n105 python3 /other/helper.py"
            with patch.object(plugin_migration.subprocess, "run", side_effect=[
                    subprocess.CompletedProcess([], 0, names), subprocess.CompletedProcess([], 0, args)]):
                with self.assertRaises(InstallError) as raised:
                    plugin_migration.require_quiescence(agent, [Path('/copied/runtime')])
            self.assertEqual(raised.exception.details["blockers"], [
                {"pid": 101, "reason": "native_host"}, {"pid": 102, "reason": "copied_runtime"},
                {"pid": 103, "reason": "copied_runtime"}, {"pid": 104, "reason": "native_host"}])

    def test_duplicate_match_counts_once_and_preserves_native_reason(self):
        with patch.object(plugin_migration.subprocess, "run", side_effect=[
                subprocess.CompletedProcess([], 0, "101 /copied/runtime/codex"),
                subprocess.CompletedProcess([], 0, "101 /copied/runtime/codex --secret=hidden")]):
            with self.assertRaises(InstallError) as raised:
                plugin_migration.require_quiescence("codex", [Path('/copied/runtime')])
        self.assertEqual(raised.exception.details["blocker_count"], 1)
        self.assertEqual(raised.exception.details["blockers"], [{"pid": 101, "reason": "native_host"}])

    def test_truncated_linux_host_names_use_executable_identity(self):
        for agent in ("codex", "claude"):
            for executable, expected in ((f"/opt/Host Folder/{agent}-app-server", "QUIESCENCE_REQUIRED"),
                                         ("/opt/unrelated-program", None)):
                with patch.object(plugin_migration.sys, "platform", "linux"), \
                        patch.object(plugin_migration.os, "readlink", return_value=executable), \
                        patch.object(plugin_migration.subprocess, "run", side_effect=[
                            subprocess.CompletedProcess([], 0, f"101 {(agent+'-app-server')[:15]}"),
                            subprocess.CompletedProcess([], 0, "101 unrelated arguments")]):
                    if expected:
                        with self.assertRaises(InstallError) as raised:
                            plugin_migration.require_quiescence(agent)
                        self.assertEqual(raised.exception.code, expected)
                    else:
                        plugin_migration.require_quiescence(agent)

    def test_unusable_process_observations_fail_closed(self):
        for output in ("", "101", "101 codex\n101 codex", "not-a-pid codex"):
            for column in ("comm", "args"):
                with patch.object(plugin_migration.subprocess, "run", side_effect=lambda argv, **kw: subprocess.CompletedProcess(
                        argv, 0, output if argv[-1] == f"pid=,{column}=" else "101 python3")):
                    with self.assertRaises(InstallError) as raised:
                        plugin_migration.require_quiescence("codex")
                self.assertEqual(raised.exception.code, "QUIESCENCE_UNKNOWN")
        with patch.object(plugin_migration.subprocess, "run", side_effect=subprocess.CalledProcessError(1, ["ps"], stderr="secret")):
            with self.assertRaises(InstallError) as raised:
                plugin_migration.require_quiescence("codex")
        self.assertEqual(raised.exception.code, "QUIESCENCE_UNKNOWN")
        self.assertNotIn("secret", str(raised.exception))

    def test_quiescence_malformed_process_identity_still_fails_closed(self):
        for pid in ("invalid", "0", "²"):
            with patch.object(plugin_migration.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, f"{pid} codex --secret=hidden")):
                with self.assertRaises(InstallError) as raised:
                    plugin_migration.require_quiescence("codex")
            self.assertEqual(raised.exception.code, "QUIESCENCE_UNKNOWN")
            self.assertNotIn("hidden", str(raised.exception))

    def test_remote_unchanged_still_rejects_copied_native_coexistence(self):
        native = FakeNative(self.base)
        root = marketplace(self.base / "source", "codex", market="nebius-ps-services", names=("skills",))
        installer.run(self.args("--local", str(root)), native)
        copied = Path(native.env["HOME"]) / ".agents/skills/chosen"
        write(copied / "SKILL.md", "copied content must survive")
        write(copied / ".install-source-id", "local:" + str(root / "skills"))
        native.effects.clear()
        with patch.object(Migration, "quiet", lambda self: None):
            result = installer.run(self.args("--remote", "example/fixture", "--plugin", "skills"), native)
        self.assertEqual(result["results"][0].get("code"), "MIXED_INSTALLATION")
        self.assertEqual((copied / "SKILL.md").read_text(), "copied content must survive")
        self.assertFalse(any(e[0] in {"install", "remove"} for e in native.effects))

    def test_codex_accepts_claude_manifest_and_prefers_codex_when_present(self):
        package = self.base / "package"
        write(package / ".claude-plugin/plugin.json", {"name": "one", "version": "claude"})
        self.assertEqual(installer.manifest(package, "codex")["version"], "claude")
        write(package / ".codex-plugin/plugin.json", {"name": "one", "version": "codex"})
        self.assertEqual(installer.manifest(package, "codex")["version"], "codex")

    def test_portable_manifest_identity_and_overlay_precedence(self):
        package = self.base / "package"
        portable = {"name": "one", "version": "1.0.0"}
        write(package / "plugin.json", portable)
        write(package / ".codex-plugin/plugin.json", {"name": "wrong", "version": "9.0.0",
              "skills": "./wrong", "mcpServers": "./wrong.json", "hooks": "./fallback.json"})
        value = installer.manifest(package, "codex")
        self.assertEqual(value.get("hooks"), "./fallback.json")
        self.assertEqual(value["name"], "one")
        self.assertEqual(value["version"], "1.0.0")
        self.assertNotIn("skills", value)
        self.assertNotIn("mcpServers", value)
        for overlay in ({}, {"name": "wrong", "version": "9.0.0", "hooks": []}):
            write(package / "plugin.json", {**portable, "extensions": {"com.openai": overlay}})
            value = installer.manifest(package, "codex")
            self.assertEqual(value["name"], "one")
            self.assertEqual(value["version"], "1.0.0")
            self.assertEqual(value.get("hooks"), overlay.get("hooks"))

    def test_portable_mcp_only_package_has_optional_skills(self):
        package = self.base / "package"
        write(package / "plugin.json", {"name": "one", "version": "1.0.0"})
        write(package / "mcp.json", {"mcpServers": {"docs": {"type": "streamable-http", "url": "https://example.com/mcp"}}})
        result = installer.component_report(FakeNative(self.base), "one@market", package)
        self.assertEqual(result["skills"], [])
        self.assertEqual(result["mcp_servers"], ["docs"])

    def test_claude_components_include_defaults_and_merge_declared_mcp(self):
        native = FakeNative(self.base, "claude")
        package = self.base / "package"
        hook = {"Stop": [{"hooks": [{"type": "command", "command": "true"}]}]}
        write(package / "skills/default/SKILL.md", "default skill")
        write(package / "extra/custom/SKILL.md", "custom skill")
        write(package / "hooks/hooks.json", {"hooks": hook})
        write(package / ".mcp.json", {"mcpServers": {"default": {"command": "unavailable-fixture-executable"}}})
        write(package / "extra-mcp.json", {"mcpServers": {"extra": {"url": "https://example.com/mcp"}}})
        write(package / ".claude-plugin/plugin.json", {"name": "one", "skills": "./extra",
              "hooks": hook, "mcpServers": ["./extra-mcp.json", {"default": {"url": "https://example.com/mcp"}}]})
        result = installer.component_report(native, "one@market", package)
        self.assertEqual(result["skills"], ["custom", "default"])
        self.assertEqual(result["hook_handlers"], 2)
        self.assertEqual(result["mcp_servers"], ["default", "extra"])
        self.assertEqual(result["missing_mcp_dependencies"], [])

    def test_explicit_empty_codex_hooks_replace_default_discovery(self):
        package = self.base / "package"
        write(package / "hooks/hooks.json", {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "true"}]}]}})
        for empty in ({}, []):
            write(package / ".codex-plugin/plugin.json", {"name": "one", "hooks": empty})
            result = installer.component_report(FakeNative(self.base), "one@market", package)
            self.assertEqual(result["hook_handlers"], 0)
            self.assertEqual(result["hook_trust"], "not_required")

    def test_codex_component_defaults_follow_selected_manifest_format(self):
        package = self.base / "package"
        write(package / "skills/default/SKILL.md", "default skill")
        write(package / ".codex-plugin/plugin.json", {"name": "one", "skills": []})
        write(package / "mcp.json", {"mcpServers": {"portable": {"url": "https://example.com/mcp"}}})
        result = installer.component_report(FakeNative(self.base), "one@market", package)
        self.assertEqual(result["skills"], ["default"])
        self.assertEqual(result["mcp_servers"], [])
        write(package / ".mcp.json", {"mcpServers": {"compatibility": {"url": "https://example.com/mcp"}}})
        result = installer.component_report(FakeNative(self.base), "one@market", package)
        self.assertEqual(result["mcp_servers"], ["compatibility"])
        write(package / "plugin.json", {"name": "one"})
        result = installer.component_report(FakeNative(self.base), "one@market", package)
        self.assertEqual(result["mcp_servers"], ["portable"])
        (package / "mcp.json").unlink()
        result = installer.component_report(FakeNative(self.base), "one@market", package)
        self.assertEqual(result["mcp_servers"], [])

    def test_null_codex_components_use_native_defaults(self):
        package = self.base / "package"
        write(package / ".codex-plugin/plugin.json", {"name": "one", "skills": None, "hooks": None, "mcpServers": None})
        write(package / "skills/default/SKILL.md", "default skill")
        write(package / "hooks/hooks.json", {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "true"}]}]}})
        write(package / ".mcp.json", {"mcpServers": {"docs": {"url": "https://example.com/mcp"}}})
        result = installer.component_report(FakeNative(self.base), "one@market", package)
        self.assertEqual(result["skills"], ["default"])
        self.assertEqual(result["hook_handlers"], 1)
        self.assertEqual(result["mcp_servers"], ["docs"])

    def test_remote_malformed_local_source_has_outcome_and_preserves_siblings(self):
        native = FakeNative(self.base)
        root = marketplace(self.base / "source", "codex", names=("one", "two", "three"))
        native.root = root
        path = root / ".agents/plugins/marketplace.json"
        data = json.loads(path.read_text())
        data["plugins"][1]["source"]["path"] = 17
        write(path, data)
        result = installer.run(self.args("--remote", "owner/repo", "--all"), native)
        self.assertEqual([r["status"] for r in result["results"]], ["installed", "failed", "installed"])
        self.assertEqual(result["results"][1]["code"], "INVALID_SOURCE")
        self.assertEqual([r["id"] for r in native.rows], ["one@fixture-market", "three@fixture-market"])

    def test_missing_local_source_path_is_rejected_before_native_install(self):
        for source in ({"source": "local"}, {"source": "local", "path": None}):
            with self.subTest(source=source), self.assertRaises(InstallError):
                installer.local_package(self.base, {"name": "one", "source": source})

    def test_local_skips_remote_entries_before_registration_and_consent(self):
        for agent in ("codex", "claude"):
            root = marketplace(self.base / agent / "source", agent)
            native = FakeNative(self.base / agent, agent)
            args = self.args("--local", str(root), "--trust-and-enable-hooks")
            path = root / (".agents/plugins/marketplace.json" if agent == "codex"
                           else ".claude-plugin/marketplace.json")
            data = json.loads(path.read_text())
            remote = {"source": "github", "repo": "unpublished/location"}
            data["plugins"][1]["source"] = remote
            write(path, data)
            installer.continuation_basis(args, native, root)
            report = installer.run(args, native)
            self.assertEqual([row["status"] for row in report["results"]], ["installed", "skipped_remote"])
            self.assertNotIn("unpublished", str(report))
            self.assertNotIn(("install", "two@fixture-market"), native.effects)
            self.assertNotIn(("hooks", "two@fixture-market"), native.effects)
            self.assertIn("Skipped remote", installer.operator_summary(report))
            data["plugins"][0]["source"] = remote
            write(path, data)
            native.effects.clear()
            self.assertEqual([r["status"] for r in installer.run(args, native)["results"]],
                             ["skipped_remote"] * 2)
            self.assertFalse(native.effects)

    def test_registration_cannot_swap_local_entry_for_remote(self):
        native = FakeNative(self.base)
        root = marketplace(self.base / "source", "codex", names=("one",))
        path = root / ".agents/plugins/marketplace.json"
        add = native.add_marketplace

        def change(source):
            data = json.loads(path.read_text())
            data["plugins"][0]["source"] = {"source": "git", "url": "https://example.com/plugin"}
            write(path, data)
            return add(source)

        with patch.object(native, "add_marketplace", change):
            result = installer.run(self.args("--local", str(root)), native)
        self.assertEqual(result["results"][0]["code"], "SOURCE_CHANGED")
        self.assertFalse(native.rows)

    def test_local_installs_all_and_is_idempotent_both_hosts(self):
        for agent in ("codex", "claude"):
            with self.subTest(agent=agent):
                root = marketplace(self.base / agent / "source", agent)
                native = FakeNative(self.base / agent, agent)
                result = installer.run(self.args("--local", str(root / "one"), "--agent", agent), native)
                self.assertEqual([r["status"] for r in result["results"]], ["installed", "installed"])
                self.assertEqual(result["results"][0]["missing_mcp_dependencies"], ["fixture"])
                result = installer.run(self.args("--local", str(root), "--agent", agent), native)
                self.assertEqual([r["status"] for r in result["results"]], ["unchanged", "unchanged"])
                write(root / "one/chosen/new.txt", "dirty source bytes")
                result = installer.run(self.args("--local", str(root), "--agent", agent), native)
                self.assertEqual([r["status"] for r in result["results"]], ["installed", "unchanged"])
                self.assertEqual((Path(native.rows[-1]["installPath"]) / "chosen/new.txt").read_text(), "dirty source bytes")
                (root / "one/chosen/new.txt").unlink()
                write(root / "one/chosen/SKILL.md", "edited local skill")
                result = installer.run(self.args("--local", str(root), "--agent", agent), native)
                self.assertEqual(result["results"][0]["status"], "installed")
                chosen = Path(native.rows[-1]["installPath"]) / "chosen"
                self.assertFalse((chosen / "new.txt").exists())
                self.assertEqual((chosen / "SKILL.md").read_text(), "edited local skill")

    def test_default_local_uses_caller_git_root_and_executing_host(self):
        for agent in ("codex", "claude"):
            with self.subTest(agent=agent):
                root = marketplace(self.base / agent / "source", agent)
                native = FakeNative(self.base / agent, agent)
                with chdir(root / "one"), patch.dict(os.environ, {"SKILLS_AGENT": agent}), patch.object(installer, "Native", return_value=native) as constructor:
                    first = installer.run(self.args())
                    second = installer.run(self.args("--agent", agent))
                self.assertEqual(constructor.call_args.args, (agent,))
                self.assertEqual(first["agent"], agent)
                self.assertEqual([r["status"] for r in first["results"]], ["installed", "installed"])
                self.assertEqual([r["status"] for r in second["results"]], ["unchanged", "unchanged"])
                self.assertEqual(native.effects[0], ("marketplace", str(root), None))

    def test_default_local_rejects_remote_modifiers_before_effects(self):
        native = FakeNative(self.base)
        for flags in (("--plugin", "one"), ("--all",), ("--ref", "main")):
            with self.subTest(flags=flags), self.assertRaises(InstallError) as caught:
                installer.run(self.args(*flags), native)
            self.assertEqual(caught.exception.code, "INVALID_OPTIONS")
        self.assertEqual(native.effects, [])
        self.assertFalse(native.home.exists())

    def test_default_local_outside_git_never_falls_back_to_helper_repo(self):
        native = FakeNative(self.base)
        with chdir(self.base), self.assertRaises(InstallError):
            installer.run(self.args(), native)
        self.assertEqual(native.effects, [])

    def test_explicit_actions_never_inherit_default_local(self):
        for flags in (("--check",), ("--check", "one@fixture-market"),
                      ("--update", "one@fixture-market"), ("--remove", "one@fixture-market"),
                      ("--remote", "example/repo", "--all")):
            with self.subTest(flags=flags):
                args = self.args(*flags)
                installer.validate(args)
                self.assertIsNone(args.local)

    def test_help_without_action_has_no_installation_effects(self):
        output = io.StringIO()
        with patch.object(installer, "Native") as native, patch.object(installer.tempfile, "TemporaryDirectory") as temporary:
            with patch("sys.stdout", output), self.assertRaises(SystemExit) as caught:
                installer.main(["--help"])
            self.assertEqual(caught.exception.code, 0)
            native.assert_not_called()
            temporary.assert_not_called()
        self.assertIn("With no action selected", output.getvalue())

    def test_remote_requires_selection_before_effects(self):
        native = FakeNative(self.base)
        with self.assertRaises(InstallError):
            installer.run(self.args("--remote", "owner/repo"), native)
        self.assertEqual(native.effects, [])
        native.root = marketplace(self.base / "source", "codex")
        output = installer.run(self.args("--remote", "owner/repo", "--plugin", "two", "--ref", "main"), native)
        self.assertEqual([r["plugin"] for r in output["results"]], ["two@fixture-market"])
        self.assertEqual(native.effects[0], ("marketplace", "owner/repo", "main"))

    def test_selected_lifecycle_does_not_query_unrelated_catalogs(self):
        for agent in ("codex", "claude"):
            native = FakeNative(self.base / agent, agent)
            root = marketplace(self.base / agent / "source", agent, names=("one",))
            native.root = root
            original = native.installed

            def scoped(marketplace=None):
                if marketplace != "fixture-market":
                    raise InstallError("NATIVE_TIMEOUT", "Unrelated catalog unavailable")
                return original(marketplace)

            with patch.object(native, "installed", side_effect=scoped):
                for action in (("--local", str(root)), ("--check", "one@fixture-market"),
                               ("--update", "one@fixture-market"), ("--remove", "one@fixture-market"),
                               ("--remote", "owner/repo", "--plugin", "one")):
                    result = installer.run(self.args(*action, "--agent", agent), native)
                    self.assertTrue(all(r["status"] != "failed" for r in result["results"]))

    def test_local_preflight_reports_active_consumers_before_native_inventory(self):
        native = FakeNative(self.base)
        root = marketplace(self.base / "source", "codex", market="nebius-ps-services", names=("skills",))
        with patch.object(native, "installed", side_effect=AssertionError("Inventory called before preflight")):
            with patch.object(Migration, "inspect", side_effect=InstallError("QUIESCENCE_REQUIRED", "Active consumer")):
                with self.assertRaises(InstallError) as raised:
                    installer.run(self.args("--local", str(root)), native)
        self.assertEqual(raised.exception.code, "QUIESCENCE_REQUIRED")
        self.assertEqual(native.effects, [])

    def test_native_inventory_scopes_codex_and_filters_claude(self):
        for agent in ("codex", "claude"):
            calls = []

            def runner(argv, **kwargs):
                calls.append(argv)
                rows = [{"id": "one@chosen"}, {"id": "other@unrelated"}]
                return subprocess.CompletedProcess(argv, 0, json.dumps({"installed": rows} if agent == "codex" else rows), "")

            native = Native(agent, env={"HOME": str(self.base)}, runner=runner)
            self.assertEqual([r["id"] for r in native.installed("chosen")], ["one@chosen"])
            self.assertEqual(calls, [[agent, "plugin", "list", *(["--marketplace", "chosen"] if agent == "codex" else []), "--json"]])

    def test_batch_failure_preserves_prior_success(self):
        native = FakeNative(self.base)
        root = marketplace(self.base / "source", "codex")
        native.fail = "two@fixture-market"
        output = installer.run(self.args("--local", str(root)), native)
        self.assertEqual([r["status"] for r in output["results"]], ["installed", "failed"])
        self.assertEqual([r["id"] for r in native.rows], ["one@fixture-market"])

    def test_check_is_read_only_remove_preserves_data_and_siblings(self):
        native = FakeNative(self.base)
        root = marketplace(self.base / "source", "codex")
        installer.run(self.args("--local", str(root)), native)
        data = write(native.home / "plugins/data/one/state", "private")
        before = fingerprint(native.home)
        installer.run(self.args("--check", "one@fixture-market"), native)
        self.assertEqual(before, fingerprint(native.home))
        result = installer.run(self.args("--remove", "one@fixture-market"), native)
        self.assertEqual(result["results"][0]["persistent_data"], "preserved")
        self.assertEqual(data.read_text(), "private")
        self.assertEqual([r["id"] for r in native.rows], ["two@fixture-market"])

    def test_check_reports_native_builtins_without_inventing_a_package_path(self):
        native = FakeNative(self.base, "claude")
        native.rows = [{"id": "fixture@builtin", "scope": "user", "enabled": True}]
        result = installer.run(self.args("--check", "--agent", "claude"), native)
        self.assertEqual(result["results"], [{"plugin": "fixture@builtin", "status": "native_builtin",
                                              "enabled": True, "components": "host_managed"}])
        self.assertEqual(native.effects, [])

    def test_receipt_directory_cannot_redirect_removal(self):
        native = FakeNative(self.base)
        root = marketplace(self.base / "source", "codex", names=("one",))
        installer.run(self.args("--local", str(root)), native)
        receipts = native.home / "plugins/install-plugins/receipts"
        outside = receipts.with_name("preserved")
        receipts.rename(outside)
        receipts.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(InstallError):
            installer.run(self.args("--remove", "one@fixture-market"), native)
        self.assertTrue((outside / "one@fixture-market.json").is_file())
        self.assertEqual([r["id"] for r in native.rows], ["one@fixture-market"])

    def test_invalid_explicit_values_cannot_select_another_operation(self):
        for argv in (["--local", ""], ["--remote", ""], ["--update", ""], ["--remove", ""],
                     ["--ref", ""], ["--remote", "./repo", "--all"], ["--remote", "../repo", "--all"],
                     ["--remote=-bad/repo", "--all"], ["--remote", "owner/..", "--all"],
                     ["--remote", "org/repo", "--all", "--ref", "refs//heads/main"]):
            with self.subTest(argv=argv), self.assertRaises(InstallError):
                installer.validate(self.args(*argv))

    def test_unchanged_local_update_preserves_hook_work(self):
        for agent in ("codex", "claude"):
            with self.subTest(agent=agent):
                native = FakeNative(self.base / agent, agent)
                root = marketplace(self.base / agent / "repo", agent, names=("one",))
                installer.run(self.args("--local", str(root), "--agent", agent), native)
                if agent == "claude":
                    native.sources[0]["source"] = "directory"
                opts = self.args("--update", "one@fixture-market", "--agent", agent, "--trust-and-enable-hooks")
                report = installer.run(opts, native)["results"][0]
                self.assertEqual(report["status"], "unchanged")
                self.assertIn(("hooks", "one@fixture-market"), native.effects)

    def test_local_update_respects_unavailable_catalog_entry(self):
        native = FakeNative(self.base)
        root = marketplace(self.base / "source", "codex", names=("one",))
        installer.run(self.args("--local", str(root)), native)
        path = root / ".agents/plugins/marketplace.json"
        catalog = json.loads(path.read_bytes())
        catalog["plugins"][0]["policy"] = {"installation": "NOT_AVAILABLE"}
        write(path, catalog)
        native.effects.clear()
        with self.assertRaises(InstallError) as err:
            installer.run(self.args("--update", "one@fixture-market"), native)
        self.assertEqual(err.exception.code, "PLUGIN_UNAVAILABLE")
        self.assertFalse(native.effects)

    def test_malformed_pending_recovery_returns_safe_structured_error(self):
        native = FakeNative(self.base)
        journal = native.home / "plugins/install-plugins/backups/unfinished/journal.json"
        for malformed in ("[]", json.dumps(dict(version=1, agent="codex", home=str(native.home),
                                               plugin="skills@nebius-ps-services", status="prepared"))):
            with self.subTest(size=len(malformed)):
                write(journal, malformed)
                with self.assertRaises(InstallError) as error:
                    recover_pending(native)
                self.assertEqual(error.exception.code, "RECOVERY_REQUIRED")
                self.assertEqual(journal.read_text(), malformed)

    def test_update_scope_is_explicit(self):
        native = FakeNative(self.base)
        root = marketplace(self.base / "source", "codex")
        installer.run(self.args("--local", str(root)), native)
        with self.assertRaisesRegex(InstallError, "other plugins"):
            installer.run(self.args("--update", "one@fixture-market"), native)

    def test_codex_local_update_rejects_bad_source_before_replacing_cache(self):
        native = FakeNative(self.base)
        root = marketplace(self.base / "source", "codex", names=("one",))
        installer.run(self.args("--local", str(root)), native)
        installed = Path(native.rows[0]["installPath"])
        before = fingerprint(installed)
        path = root / "one/.codex-plugin/plugin.json"
        value = json.loads(path.read_text())
        value["skills"] = ["./missing"]
        write(path, value)
        native.effects.clear()
        with self.assertRaises(InstallError):
            installer.run(self.args("--update", "one@fixture-market"), native)
        self.assertEqual(native.effects, [])
        self.assertEqual(fingerprint(installed), before)

    def test_codex_local_update_checks_source_stability_and_installed_parity(self):
        for target, code in (("source", "SOURCE_CHANGED"), ("installed", "INSTALL_MISMATCH")):
            with self.subTest(target=target):
                native = FakeNative(self.base / target)
                root = marketplace(self.base / target / "source", "codex", names=("one",))
                installer.run(self.args("--local", str(root)), native)
                original = native.install
                def changed(plugin_id, **kwargs):
                    installed = original(plugin_id, **kwargs)
                    package = root / "one" if target == "source" else installed
                    write(package / "chosen/drift.txt", "concurrent change")
                    return installed
                with patch.object(native, "install", side_effect=changed):
                    with self.assertRaises(InstallError) as raised:
                        installer.run(self.args("--update", "one@fixture-market"), native)
                    self.assertEqual(raised.exception.code, code)

    def test_claude_local_update_refreshes_same_version_with_data_retained(self):
        native = FakeNative(self.base, "claude")
        root = marketplace(self.base / "source", "claude", names=("one",))
        installer.run(self.args("--local", str(root), "--agent", "claude"), native)
        native.sources[0]["source"] = "directory"
        private = write(native.home / "plugins/data/one/state", "preserved")
        write(root / "one/chosen/changed.txt", "new source")
        result = installer.run(self.args("--update", "one@fixture-market", "--agent", "claude"), native)
        self.assertEqual(result["results"][0]["status"], "updated")
        self.assertIn(("remove", "one@fixture-market"), native.effects)
        self.assertEqual(private.read_text(), "preserved")
        self.assertEqual(fingerprint(root / "one"), fingerprint(Path(native.rows[0]["installPath"])))

    def test_local_source_collision_and_symlink_fail_before_install(self):
        native = FakeNative(self.base)
        root = marketplace(self.base / "source", "codex")
        native.sources = [{"name": "fixture-market", "path": "/different/source"}]
        with self.assertRaises(InstallError):
            installer.run(self.args("--local", str(root)), native)
        self.assertEqual(native.effects, [])
        native.sources = []
        (root / "one/chosen/alias").symlink_to(root / "one/chosen/SKILL.md")
        with self.assertRaises(InstallError):
            installer.run(self.args("--local", str(root)), native)
        self.assertNotIn(("install", "one@fixture-market"), native.effects)

    def test_native_schema_and_home_fail_closed(self):
        for value in ({}, {"unexpected": []}, {"installed": [{}]}):
            def runner(*args, **kwargs):
                return subprocess.CompletedProcess(args, 0, json.dumps(value), "")
            with self.assertRaises(InstallError):
                Native("codex", env={"HOME": str(self.base)}, runner=runner).installed()
        with self.assertRaises(InstallError):
            Native("codex", env={"CODEX_HOME": "relative"})

    def test_remote_rejects_credentials_shell_and_bad_refs(self):
        for source in ("https://token@example.com/repo", "https://example.com/repo?token=secret", "/tmp/repo", "-danger"):
            with self.assertRaises(InstallError):
                remote_source(source)
        for ref in ("--bad", "x..y", "main\ncommand"):
            with self.assertRaises(InstallError):
                remote_source("owner/repo", ref)

    def test_malformed_remote_components_are_refused_before_install(self):
        for field, value in (("skills", [None]), ("hooks", {"Stop": None}), ("mcpServers", {"mcpServers": []})):
            native = FakeNative(self.base / field)
            root = marketplace(self.base / field / "source", "codex")
            native.root = root
            path = root / "one/.codex-plugin/plugin.json"
            manifest = json.loads(path.read_text())
            manifest[field] = value
            write(path, manifest)
            result = installer.run(self.args("--remote", "owner/repo", "--plugin", "one"), native)
            self.assertEqual(result["results"][0]["code"], "INVALID_PACKAGE")
            self.assertFalse(any(e[0] == "install" for e in native.effects))

    def test_malformed_catalog_and_manifest_are_structured_failures(self):
        for index, value in enumerate(([], {"name": "fixture", "plugins": [None]},
                                       {"name": "fixture", "plugins": [{"name": "one", "policy": []}]})):
            root = marketplace(self.base / str(index), "codex")
            (root / ".agents/plugins/marketplace.json").write_text(json.dumps(value))
            with self.assertRaises(InstallError):
                installer.catalog(root, "codex")
        package = root / "one"
        (package / ".codex-plugin/plugin.json").write_text("[]")
        with self.assertRaises(InstallError):
            installer.manifest(package, "codex")
        write(package / "plugin.json", {"extensions": {"com.openai": []}})
        with self.assertRaises(InstallError):
            installer.manifest(package, "codex")

    def test_fingerprint_tracks_executable_bits_and_rejects_special_files(self):
        root = self.base / "package"
        path = write(root / "tool", "fixture")
        before = fingerprint(root)
        path.chmod(0o700)
        self.assertNotEqual(fingerprint(root), before)
        os.mkfifo(root / "pipe")
        with self.assertRaises(InstallError):
            fingerprint(root)

    def test_default_host_and_explicit_override(self):
        native = FakeNative(self.base)
        with patch.dict(os.environ, {"CLAUDECODE": "1"}, clear=True):
            self.assertEqual(installer.run(self.args("--remove", "one@market"), native)["agent"], "claude")
            self.assertEqual(installer.run(self.args("--remove", "one@market", "--agent", "codex"), native)["agent"], "codex")


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="plugin-migration-test-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.native = FakeNative(self.base)
        self.package = self.base / "source/skills"
        write(self.package / "chosen/SKILL.md", "# fixture")
        template = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": 'python3 "${CODEX_HOME:-$HOME/.codex}/hooks/guard.py"', "timeout": 3}]}]}}
        write(self.package / "chosen/assets/hooks.json.template", template)
        self.copy = Path(self.native.env["HOME"]) / ".agents/skills/chosen"
        write(self.copy / "SKILL.md", "local edits retained in backup")
        write(self.copy / ".install-source-id", "local:" + str(self.package))
        self.hook = write(self.native.home / "hooks/guard.py", "# owned hook")
        sha = hashlib.sha256(self.hook.read_bytes()).hexdigest()
        self.proof = write(self.native.home / ".install-hooks-state/hook-files.tsv", f"guard.py\tlocal:{self.package}/chosen/assets/hooks\tguard.py\t{sha}\t{sha}\n")
        self.settings = write(self.native.home / "hooks.json", {**template, "unrelated": True})
        self.sentinel = write(self.native.home / "task-state/session/current.md", "preserve private state")
        self.before = {p: p.read_bytes() for p in (self.hook, self.proof, self.settings, self.copy / "SKILL.md")}

    def migration(self):
        return Migration(self.native, self.package, quiescence=lambda *args: None)

    def test_rollback_preserves_destination_recreated_after_preflight(self):
        tx = self.migration()
        tx.inspect()
        tx.apply()
        original = plugin_migration.regular
        injected = False

        def concurrent_writer(path, *args, **kwargs):
            nonlocal injected
            result = original(path, *args, **kwargs)
            # The last provenance preflight finishes after destination checks.
            if path == self.proof and not injected:
                injected = True
                write(self.hook, "concurrent hook contents")
            return result

        with patch("plugin_migration.regular", side_effect=concurrent_writer):
            with self.assertRaises(InstallError) as raised:
                tx.rollback()
        self.assertEqual(raised.exception.code, "RECOVERY_REQUIRED")
        self.assertEqual(self.hook.read_text(), "concurrent hook contents")
        self.assertTrue(any(p.read_bytes() == self.before[self.hook]
                            for p in tx.backup.iterdir() if p.is_file() and p.name.isdigit()))
        self.assertNotEqual(json.loads((tx.backup / "journal.json").read_text())["status"], "rolled-back")

    def test_owned_migration_preserves_private_state_and_can_roll_back(self):
        tx = self.migration()
        self.assertTrue(tx.inspect())
        tx.apply()
        self.assertFalse(self.copy.exists())
        self.assertEqual(json.loads(self.settings.read_text())["hooks"]["PreToolUse"], [])
        self.assertTrue(json.loads(self.settings.read_text())["unrelated"])
        self.assertEqual(self.sentinel.read_text(), "preserve private state")
        tx.rollback()
        for path, data in self.before.items():
            self.assertEqual(path.read_bytes(), data)

    def test_hook_trust_state_is_preserved_and_inline_commands_are_refused(self):
        config = write(self.native.home / "config.toml",
                       '[hooks.state.fixture]\nenabled = true\ntrusted_hash = "fixture-hash"\n')
        before = config.read_bytes()
        tx = self.migration()
        self.assertTrue(tx.inspect())
        tx.apply()
        self.assertEqual(config.read_bytes(), before)
        tx.rollback()
        self.assertEqual(config.read_bytes(), before)
        config.write_text(config.read_text() + '\n[[hooks.Stop]]\nmatcher = "*"\n'
                          '[[hooks.Stop.hooks]]\ntype = "command"\ncommand = "fixture"\n')
        with self.assertRaises(InstallError) as raised:
            self.migration().inspect()
        self.assertEqual(raised.exception.code, "INLINE_HOOKS")

    def test_custom_registration_modified_hook_foreign_copy_block(self):
        for change in ("matcher", "timeout", "event", "hook", "owner"):
            with self.subTest(change=change):
                for p, data in self.before.items():
                    p.write_bytes(data)
                write(self.copy / ".install-source-id", "local:" + str(self.package))
                value = json.loads(self.settings.read_text())
                if change == "matcher":
                    value["hooks"]["PreToolUse"][0]["matcher"] = "custom"
                elif change == "timeout":
                    value["hooks"]["PreToolUse"][0]["hooks"][0]["timeout"] = 99
                elif change == "event":
                    value["hooks"]["Stop"] = value["hooks"].pop("PreToolUse")
                elif change == "hook":
                    self.hook.write_text("custom hook")
                else:
                    write(self.copy / ".install-source-id", "local:/foreign")
                write(self.settings, value)
                before = fingerprint(self.native.home)
                with self.assertRaises(InstallError):
                    self.migration().inspect()
                self.assertEqual(fingerprint(self.native.home), before)

    def test_recovery_restores_interrupted_moves_and_rejects_concurrent_edits(self):
        tx = self.migration()
        tx.inspect()
        tx.apply()
        def selected_inventory(marketplace=None):
            self.assertEqual(marketplace, "nebius-ps-services")
            return []
        with patch.object(self.native, "installed", side_effect=selected_inventory):
            with patch("plugin_migration.require_quiescence", lambda *args: None), patch.object(Migration, "quiet", lambda self: None):
                recover_pending(self.native)
        self.assertEqual(self.settings.read_bytes(), self.before[self.settings])
        self.assertTrue(self.copy.exists())
        tx = self.migration()
        tx.inspect()
        tx.apply()
        self.settings.write_text('{"concurrent": true}')
        with patch.object(Migration, "quiet", lambda self: None), self.assertRaises(InstallError):
            recover_pending(self.native)
        self.assertEqual(self.settings.read_text(), '{"concurrent": true}')

    def test_recovery_never_removes_an_existing_native_plugin(self):
        tx = self.migration()
        tx.inspect()
        tx.apply()
        self.native.rows = [{"id": "skills@nebius-ps-services"}]
        with self.assertRaises(InstallError):
            recover_pending(self.native)
        self.assertEqual(self.native.effects, [])

    def test_local_source_identity_does_not_trust_shared_origin(self):
        unrelated = self.base / "unrelated"
        unrelated.mkdir()
        self.assertFalse(source_owned("local:" + str(unrelated), self.package))
        alias = self.base / "alias"
        alias.symlink_to(self.package)
        self.assertFalse(source_owned("local:" + str(alias), self.package))

    def test_corrupt_journal_cannot_restore_outside_home(self):
        tx = self.migration()
        tx.inspect()
        tx.apply()
        path = tx.backup / "journal.json"
        data = json.loads(path.read_text())
        data["moves"][0]["path"] = str(self.native.home / "hooks/../../outside/target")
        write(path, data)
        with self.assertRaises(InstallError):
            recover_pending(self.native)
        self.assertFalse((self.base / "outside").exists())

    def test_expired_remote_clone_proof_requires_owned_copied_source_hash(self):
        subprocess.run(["git", "init", "-q", str(self.package.parent)], check=True)
        subprocess.run(["git", "-C", str(self.package.parent), "remote", "add", "origin", "https://github.com/example/fixture.git"], check=True)
        write(self.copy / ".install-source-id", "github:example/fixture@main:skills")
        source = write(self.copy / "assets/hooks/guard.py", self.hook.read_text())
        fields = self.proof.read_text().split("\t")
        fields[1] = "local:/expired-clone/skills/chosen/assets/hooks"
        write(self.proof, "\t".join(fields))
        self.assertTrue(self.migration().inspect())
        source.write_text("different source")
        with self.assertRaises(InstallError):
            self.migration().inspect()


class ForceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="force-plugin-test-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.native = FakeNative(self.base)
        self.root = marketplace(self.base / "repo", "codex")

    def args(self, *values):
        return installer.parser().parse_args(values or ("--local", str(self.root), "--agent", "codex", "--force"))

    def test_force_requires_explicit_local_codex_before_any_effect(self):
        cases = (("--force",), ("--agent", "codex", "--force"),
                 ("--local", "--force"), ("--local", "--agent", "claude", "--force"),
                 ("--remote", "example/repo", "--all", "--agent", "codex", "--force"),
                 ("--check", "--agent", "codex", "--force"),
                 ("--update", "one@fixture-market", "--agent", "codex", "--force"),
                 ("--remove", "one@fixture-market", "--agent", "codex", "--force"))
        with patch.object(installer, "force_shutdown") as stop:
            for flags in cases:
                with self.subTest(flags=flags), self.assertRaises(InstallError) as error:
                    installer.run(self.args(*flags), self.native)
                self.assertEqual(error.exception.code, "INVALID_OPTIONS")
            stop.assert_not_called()
        self.assertFalse(self.native.home.exists())

    def test_source_and_collision_preflight_precede_shutdown(self):
        manifest_path = self.root / "one/.codex-plugin/plugin.json"
        original = manifest_path.read_text()
        for condition in ("manifest", "collision", "ownership", "mixed"):
            with self.subTest(condition=condition), patch.object(installer, "force_shutdown") as stop:
                manifest_path.write_text("{}" if condition == "manifest" else original)
                self.native.sources = ([{"name": "fixture-market", "path": "/another/source"}]
                                       if condition == "collision" else [])
                if condition in {"ownership", "mixed"}:
                    self.root = marketplace(self.base / condition, "codex", market="nebius-ps-services", names=("skills",))
                    copied = Path(self.native.env["HOME"]) / ".agents/skills/chosen"
                    write(copied / "SKILL.md", "copied")
                    if condition == "mixed":
                        write(copied / ".install-source-id", "local:" + str(self.root / "skills"))
                        self.native.rows = [{"id": "skills@nebius-ps-services", "scope": "user"}]
                with self.assertRaises(InstallError):
                    installer.run(self.args(), self.native)
                stop.assert_not_called()
                self.assertEqual(self.native.effects, [])

    def test_empty_selection_cannot_stop_sessions(self):
        write(self.root / ".agents/plugins/marketplace.json", {"name": "empty", "plugins": []})
        with patch.object(installer, "force_shutdown") as stop, self.assertRaises(InstallError):
            installer.run(self.args(), self.native)
        stop.assert_not_called()

    def test_bad_journal_status_refuses_shutdown_with_structured_error(self):
        write(self.native.home / "plugins/install-plugins/backups/unfinished/journal.json", {"status": []})
        with patch.object(installer, "force_shutdown") as stop, self.assertRaises(InstallError) as error:
            installer.run(self.args(), self.native)
        self.assertEqual(error.exception.code, "RECOVERY_REQUIRED")
        stop.assert_not_called()

    def test_pending_recovery_precedes_shutdown(self):
        write(self.native.home / "plugins/install-plugins/backups/unfinished/journal.json", {"status": "moving"})
        with patch.object(installer, "force_shutdown") as stop, self.assertRaises(InstallError) as error:
            installer.run(self.args(), self.native)
        self.assertEqual(error.exception.code, "RECOVERY_REQUIRED")
        stop.assert_not_called()
        self.assertEqual(self.native.effects, [])

    def test_default_path_never_stops_sessions(self):
        with patch.object(installer, "force_shutdown") as stop:
            output = installer.run(self.args("--local", str(self.root), "--agent", "codex"), self.native)
        stop.assert_not_called()
        self.assertNotIn("shutdown", output)

    def test_shutdown_runs_after_preflight_and_before_second_preflight(self):
        order = []
        original = installer.local_preflight
        def preflight(*args, **kwargs):
            order.append(("preflight", kwargs.get("check_quiescence", True)))
            return original(*args, **kwargs)
        def stop(native, paths, report):
            self.assertEqual(native.effects, [])
            order.append("stop")
            report.update(status="quiescent", daemon="notRunning")
        with patch.object(installer, "local_preflight", side_effect=preflight), patch.object(installer, "force_shutdown", side_effect=stop):
            output = installer.run(self.args(), self.native)
        self.assertEqual(order, [("preflight", False), "stop", ("preflight", True)])
        self.assertEqual(output["shutdown"]["status"], "quiescent")
        self.assertTrue(all(row["status"] == "installed" for row in output["results"]))

    def test_failed_shutdown_prevents_install_and_preserves_effect_report(self):
        def stop(native, paths, report):
            report.update(status="stopping", daemon="stopped", term_sent=1)
            raise InstallError("QUIESCENCE_REQUIRED", "Restarted host")
        with patch.object(installer, "force_shutdown", side_effect=stop), self.assertRaises(InstallError) as error:
            installer.run(self.args(), self.native)
        self.assertEqual(error.exception.details["shutdown"]["term_sent"], 1)
        self.assertEqual(self.native.effects, [])

    def test_later_install_failure_keeps_separate_shutdown_result(self):
        self.native.fail = "one@fixture-market"
        with patch.object(installer, "force_shutdown", side_effect=lambda native, paths, report: report.update(status="quiescent")):
            output = installer.run(self.args(), self.native)
        self.assertEqual(output["results"][0]["status"], "failed")
        self.assertEqual(output["shutdown"]["status"], "quiescent")

    def test_post_shutdown_os_and_value_errors_keep_report_in_cli_json(self):
        for exception in (FileNotFoundError("private fixture path"), ValueError("private fixture data")):
            with self.subTest(error=type(exception).__name__):
                output = io.StringIO()
                first = installer.local_preflight(self.args(), self.native, check_quiescence=False)
                with patch.object(installer, "Native", return_value=self.native), patch.object(installer, "local_preflight", side_effect=[first, exception]), patch.object(installer, "force_shutdown", side_effect=lambda native, paths, report: report.update(status="quiescent", term_sent=3)), patch.dict(os.environ, {"INSTALL_PLUGINS_SNAPSHOT": str(Path(installer.__file__).resolve().parent)}), patch("sys.stdout", new=output):
                    code = installer.main(["--local", str(self.root), "--agent", "codex", "--force"])
                result = json.loads(output.getvalue())
                self.assertEqual(code, 1)
                self.assertEqual(result["code"], "INSTALL_FAILED")
                self.assertEqual(result["details"]["shutdown"], {"status": "quiescent", "term_sent": 3})
                self.assertNotIn("private fixture", output.getvalue())
                self.assertEqual(self.native.effects, [])


class FakeProcesses:
    def __init__(self):
        self.uid = os.getuid()
        self.rows = {os.getpid(): shutdown.Process(os.getpid(), 1, self.uid, "S", "/usr/bin/python3", (1,)),
                     1000001: shutdown.Process(1000001, 1, self.uid, "S", "/Applications/Codex.app/Contents/MacOS/Codex", (2,)),
                     1000002: shutdown.Process(1000002, 1000001, self.uid, "S", "/bin/sh", (3,)),
                     1000003: shutdown.Process(1000003, 1000002, self.uid, "S", "/usr/bin/python3", (4,)),
                     1000004: shutdown.Process(1000004, 1, self.uid, "S", "/Codex Framework/helpers/renderer", (5,))}
        self.argv, self.events, self.stubborn = {}, [], set()
        self.now = 0
        self.ignore_kill = False
        self.daemon_action = lambda: None

    def arguments(self):
        return self.argv

    def snapshot(self):
        return dict(self.rows)

    def identify(self, row):
        return self.rows.get(row.pid)

    def current(self, target):
        current = self.rows.get(target.pid)
        if current and not current.same_process(target):
            raise InstallError("FORCE_PROCESS_CHANGED", "Changed process")
        return current

    def stop_daemon(self, native):
        self.events.append("daemon")
        self.daemon_action()
        return "stopped"

    def send(self, target, sig):
        if self.current(target) is None:
            return False
        self.events.append((target.pid, sig))
        if (sig == signal.SIGTERM and target.pid not in self.stubborn) or (sig == signal.SIGKILL and not self.ignore_kill):
            self.rows.pop(target.pid)
        return True

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class ShutdownTests(unittest.TestCase):
    def setUp(self):
        self.ops = FakeProcesses()
        self.report = {}
        self.native = SimpleNamespace(env={"HOME": "/fixture/home", "CODEX_HOME": "/fixture/codex"})

    def run_shutdown(self):
        with patch.object(shutdown, "require_quiescence") as quiet, patch("sys.stderr", new=io.StringIO()):
            shutdown.force_shutdown(self.native, [Path("/fixture/copied")], self.report, ops=self.ops)
            quiet.assert_called_once_with("codex", [Path("/fixture/copied")])

    def test_exact_hosts_and_descendants_only_in_child_first_order(self):
        self.run_shutdown()
        self.assertEqual(self.ops.events, ["daemon", (1000003, signal.SIGTERM), (1000002, signal.SIGTERM), (1000001, signal.SIGTERM)])
        self.assertEqual(self.report, {"status": "quiescent", "selected_processes": 3, "daemon": "stopped", "term_sent": 3, "kill_sent": 0})
        self.assertIn(1000004, self.ops.rows)
        self.assertIn(os.getpid(), self.ops.rows)

    def test_unsupported_platform_stops_before_process_observation(self):
        with patch.object(shutdown.sys, "platform", "freebsd"), patch.object(self.ops, "snapshot") as snapshot, self.assertRaises(InstallError) as error:
            self.run_shutdown()
        self.assertEqual(error.exception.code, "FORCE_UNSUPPORTED")
        snapshot.assert_not_called()
        self.assertEqual(self.ops.events, [])

    def test_daemon_reparenting_retains_captured_jobs(self):
        def reparent():
            self.ops.rows.pop(1000001)
            self.ops.rows[1000002] = replace(self.ops.rows[1000002], ppid=1)
        self.ops.daemon_action = reparent
        self.run_shutdown()
        self.assertEqual(self.report["term_sent"], 2)
        self.assertNotIn(1000002, self.ops.rows)

    def test_bounded_term_then_kill_of_remaining_identity(self):
        self.ops.stubborn = {1000003}
        self.run_shutdown()
        self.assertEqual(self.ops.events[-1], (1000003, signal.SIGKILL))
        self.assertEqual(self.report["kill_sent"], 1)
        self.assertGreaterEqual(self.ops.now, 5)
        self.assertLess(self.ops.now, 6)

    def test_surviving_process_aborts_after_bounded_wait(self):
        self.ops.stubborn, self.ops.ignore_kill = {1000003}, True
        with self.assertRaises(InstallError) as error:
            self.run_shutdown()
        self.assertEqual(error.exception.code, "FORCE_SHUTDOWN_INCOMPLETE")
        self.assertLessEqual(self.ops.now, 10)

    def test_refuse_own_host_foreign_host_and_unowned_copied_job_before_effects(self):
        for condition, code in (("ancestor", "FORCE_REQUIRES_TERMINAL"), ("foreign", "FORCE_FOREIGN_PROCESS"),
                                ("unowned", "FORCE_UNOWNED_PROCESS"), ("cycle", "FORCE_CONTEXT_UNKNOWN"),
                                ("missing_parent", "FORCE_CONTEXT_UNKNOWN")):
            with self.subTest(condition=condition):
                self.ops = FakeProcesses()
                if condition == "ancestor":
                    self.ops.rows[os.getpid()] = replace(self.ops.rows[os.getpid()], ppid=1000002)
                elif condition == "foreign":
                    self.ops.rows[1000001] = replace(self.ops.rows[1000001], uid=self.ops.uid + 1)
                elif condition == "unowned":
                    self.ops.argv[1000004] = "python3 /fixture/copied/job.py"
                else:
                    self.ops.rows[os.getpid()] = replace(self.ops.rows[os.getpid()], ppid=os.getpid() if condition == "cycle" else 2000000)
                with self.assertRaises(InstallError) as error:
                    self.run_shutdown()
                self.assertEqual(error.exception.code, code)
                self.assertEqual(self.ops.events, [])

    def test_foreign_child_is_never_selected(self):
        self.ops.rows[1000003] = replace(self.ops.rows[1000003], uid=self.ops.uid + 1)
        self.run_shutdown()
        self.assertIn(1000003, self.ops.rows)
        self.assertEqual(self.report["selected_processes"], 2)

    def test_changed_identity_after_daemon_stop_is_not_signalled(self):
        def change():
            self.ops.rows[1000003] = replace(self.ops.rows[1000003], birth=(999,))
        self.ops.daemon_action = change
        with self.assertRaises(InstallError) as error:
            self.run_shutdown()
        self.assertEqual(error.exception.code, "FORCE_PROCESS_CHANGED")
        self.assertEqual(self.ops.events, ["daemon"])

    def test_daemon_failure_never_falls_back_to_signals(self):
        def fail():
            raise InstallError("FORCE_DAEMON_UNCONFIRMED", "fixture")
        self.ops.daemon_action = fail
        with self.assertRaises(InstallError):
            self.run_shutdown()
        self.assertEqual(self.ops.events, ["daemon"])

    def test_respawn_is_reported_without_chasing_new_processes(self):
        with patch.object(shutdown, "require_quiescence", side_effect=InstallError("QUIESCENCE_REQUIRED", "respawn")), patch("sys.stderr", new=io.StringIO()), self.assertRaises(InstallError):
            shutdown.force_shutdown(self.native, [], self.report, ops=self.ops)
        self.assertEqual(len(self.ops.events), 4)
        self.assertEqual(self.report["status"], "stopping")

    def test_selected_ancestry_change_or_cycle_fails_before_daemon(self):
        original = self.ops.identify
        with patch.object(self.ops, "identify", side_effect=lambda row: replace(original(row), ppid=2)), self.assertRaises(InstallError) as error:
            self.run_shutdown()
        self.assertEqual(error.exception.code, "FORCE_PROCESS_CHANGED")
        self.ops.rows[1000001] = replace(self.ops.rows[1000001], ppid=1000003)
        with self.assertRaises(InstallError) as error:
            self.run_shutdown()
        self.assertEqual(error.exception.code, "FORCE_CONTEXT_UNKNOWN")
        self.assertEqual(self.ops.events, [])

    def test_process_snapshot_preserves_spaces_and_rejects_ambiguity(self):
        result = SimpleNamespace(returncode=0, stdout="42 1 501 S /Applications/Codex App/Codex\n")
        with patch.object(shutdown.subprocess, "run", return_value=result):
            self.assertEqual(shutdown.ProcessOps().snapshot()[42].executable, "/Applications/Codex App/Codex")
            for text in ("", "42 1 501 S\n", "0 1 501 S codex\n", result.stdout * 2):
                result.stdout = text
                with self.assertRaises(InstallError):
                    shutdown.ProcessOps().snapshot()

    def test_kernel_identity_changes_and_disappearance_never_signal(self):
        target = self.ops.rows[1000003]
        for condition in ("birth", "uid", "executable", "gone", "zombie"):
            with self.subTest(condition=condition):
                row = replace(target, **({"uid": target.uid + 1} if condition == "uid" else
                                         {"executable": "/unrelated"} if condition == "executable" else
                                         {"state": "Z"} if condition == "zombie" else {}))
                ops = shutdown.ProcessOps()
                with patch.object(ops, "snapshot", return_value={} if condition == "gone" else {row.pid: row}), patch.object(shutdown, "process_birth", return_value=(999,) if condition == "birth" else row.birth), patch.object(shutdown.os, "kill") as kill:
                    if condition in {"gone", "zombie"}:
                        self.assertFalse(ops.send(target, signal.SIGTERM))
                    else:
                        with self.assertRaises(InstallError):
                            ops.send(target, signal.SIGTERM)
                    kill.assert_not_called()

    def test_identity_rechecks_allow_reparenting_and_signal_exact_pid(self):
        target = self.ops.rows[1000003]
        row = replace(target, ppid=1)
        ops = shutdown.ProcessOps()
        with patch.object(ops, "snapshot", return_value={row.pid: row}), patch.object(shutdown, "process_birth", return_value=row.birth), patch.object(shutdown.os, "kill") as kill:
            self.assertTrue(ops.send(target, signal.SIGTERM))
            kill.assert_called_once_with(target.pid, signal.SIGTERM)

    def test_native_stop_preserves_home_and_requires_confirmed_status(self):
        result = SimpleNamespace(returncode=0, stdout='{"status":"notRunning"}')
        with patch.object(shutdown.subprocess, "run", return_value=result) as run:
            self.assertEqual(shutdown.ProcessOps().stop_daemon(self.native), "notRunning")
            self.assertEqual(run.call_args.args[0], ["codex", "app-server", "daemon", "stop"])
            self.assertEqual(run.call_args.kwargs["env"], self.native.env)
            for text in ('{"status":"stopped"}',):
                result.stdout = text
                self.assertEqual(shutdown.ProcessOps().stop_daemon(self.native), "stopped")
            for text in ('{}', '[]', '{"status":[]}', 'invalid secret fixture'):
                result.stdout = text
                with self.assertRaises(InstallError) as error:
                    shutdown.ProcessOps().stop_daemon(self.native)
                self.assertEqual(error.exception.code, "FORCE_DAEMON_UNCONFIRMED")
                self.assertNotIn(text, str(error.exception))
            result.stdout, result.returncode = '{"status":"stopped"}', 1
            with self.assertRaises(InstallError):
                shutdown.ProcessOps().stop_daemon(self.native)
        with patch.object(shutdown.subprocess, "run", side_effect=subprocess.TimeoutExpired("codex", 30)), self.assertRaises(InstallError):
            shutdown.ProcessOps().stop_daemon(self.native)


if __name__ == "__main__":
    unittest.main()
