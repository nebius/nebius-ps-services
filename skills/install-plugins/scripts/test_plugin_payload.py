"""Discovery aliases in a synthetic LinkedIn layout; never start its MCP."""
from pathlib import Path
import json
import os
import shutil
import sys
import unittest
from unittest.mock import patch

import install_plugins as installer
from plugin_native import InstallError, fingerprint
from plugin_payload import snapshot, verify_installed
from test_install_plugins import FakeNative, write
import test_install_plugins as fixtures


def linkedin(root):
    import subprocess
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    for name in ("linkedin", "test-linkedin"):
        write(root / f"skills/{name}/SKILL.md", f"---\nname: {name}\ndescription: Synthetic fixture.\n" + ("disable-model-invocation: true\n" if name.startswith("test-") else "") + "---\n")
    write(root / "plugin.json", {"name": "linkedin", "version": "0.3.0"})
    write(root / "mcp.json", {"mcpServers": {"linkedin": {"type": "stdio", "command": sys.executable,
          "args": ["-c", "raise SystemExit('fixture MCP must never run')"]}}})
    write(root / ".claude-plugin/plugin.json", {"name": "linkedin", "version": "0.3.0", "mcpServers": "./mcp.json"})
    for host, location in (("codex", ".agents/plugins"), ("claude", ".claude-plugin")):
        source = {"source": "local", "path": "./"} if host == "codex" else "./"
        write(root / location / "marketplace.json", {"name": "linkedin-local", "owner": {"name": "Fixture"}, "plugins": [{"name": "linkedin", "source": source}]})
    for parent in (".agents/skills", ".claude/skills"):
        (root / parent).mkdir(parents=True)
        (root / parent / "test-linkedin").symlink_to("../../skills/test-linkedin")
    return root


class LayoutNative(FakeNative):
    def add_marketplace(self, source, ref=None):
        result = super().add_marketplace(source, ref)
        if self.agent == "claude":
            self.sources[0]["source"] = "directory"
        return result

    def install(self, plugin_id, *, refresh=False):
        self.effects.append(("install", plugin_id))
        target = self.root if self.agent == "claude" and not getattr(self, "cached", False) else self.home / "plugins/cache/linkedin-local/linkedin/0.3.0"
        if target != self.root:
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(self.root, target, symlinks=self.agent == "claude", ignore=lambda p, names: [n for n in names if (self.agent == "codex" and (Path(p) / n).is_symlink()) or n == ".git"])
        self.rows = [{"id": plugin_id, "enabled": True, "scope": "user", "version": "0.3.0", "installPath": str(target)}]
        return target


class PayloadTests(unittest.TestCase):
    setUp = fixtures.LifecycleTests.setUp
    args = fixtures.LifecycleTests.args

    def test_linkedin_install_repeat_update_and_explicit_only(self):
        for host in ("codex", "claude"):
            with self.subTest(host=host):
                source = linkedin(self.base / host / "source")
                native = LayoutNative(self.base / host, host)
                sentinel = write(native.home / "unrelated-settings", "preserve")
                args = self.args("--local", str(source), "--agent", host)
                result = installer.run(args, native)["results"][0]
                self.assertEqual(result["status"], "installed")
                self.assertEqual(result["skills"], ["linkedin", "test-linkedin"])
                self.assertEqual(result["mcp_servers"], ["linkedin"])
                self.assertEqual(installer.run(args, native)["results"][0]["status"], "unchanged")
                write(source / "skills/linkedin/references.txt", "changed")
                native.sources[0]["source"] = "directory"
                result = installer.run(self.args("--update", "linkedin@linkedin-local", "--agent", host), native)
                self.assertEqual(result["results"][0]["status"], "updated")
                installed = Path(native.rows[0]["installPath"])
                self.assertIn("disable-model-invocation: true", (installed / "skills/test-linkedin/SKILL.md").read_text())
                self.assertEqual(sentinel.read_text(), "preserve")

    def test_required_skill_alias_is_rejected_before_native_effects(self):
        root = linkedin(self.base / "source")
        (root / "plugin.json").unlink()
        write(root / ".codex-plugin/plugin.json", {"name": "linkedin", "skills": "./.agents/skills"})
        native = LayoutNative(self.base)
        with self.assertRaises(InstallError):
            installer.run(self.args("--local", str(root)), native)
        self.assertEqual(native.effects, [])

    def test_claude_update_refreshes_added_and_removed_source_aliases(self):
        root = linkedin(self.base / "source")
        native = LayoutNative(self.base, "claude")
        native.cached = True
        args = self.args("--local", str(root), "--agent", "claude")
        installer.run(args, native)
        native.sources[0]["source"] = "directory"
        alias = root / ".agents/skills/linkedin"
        for added in (True, False):
            if added:
                alias.symlink_to("../../skills/linkedin")
            else:
                alias.unlink()
            result = installer.run(self.args("--update", "linkedin@linkedin-local", "--agent", "claude"), native)
            self.assertEqual(result["results"][0]["status"], "updated")
            self.assertEqual(installer.run(args, native)["results"][0]["status"], "unchanged")

    def test_claude_cached_aliases_match_source_on_repeat_and_update(self):
        root = linkedin(self.base / "source")
        native = LayoutNative(self.base, "claude")
        native.cached = True
        args = self.args("--local", str(root), "--agent", "claude")
        self.assertEqual(installer.run(args, native)["results"][0]["status"], "installed")
        self.assertEqual(installer.run(args, native)["results"][0]["status"], "unchanged")
        write(root / "skills/linkedin/new.txt", "new")
        native.sources[0]["source"] = "directory"
        self.assertEqual(installer.run(self.args("--update", "linkedin@linkedin-local", "--agent", "claude"), native)["results"][0]["status"], "updated")
        self.assertEqual(installer.run(args, native)["results"][0]["status"], "unchanged")
        installed = Path(native.rows[0]["installPath"])
        (installed / ".agents/skills/linkedin").symlink_to("../../skills/linkedin")
        result = installer.run(args, native)["results"][0]
        self.assertEqual(result["code"], "INSTALL_MISMATCH")

    def test_unsafe_aliases_special_files_and_migration_remain_rejected(self):
        root = linkedin(self.base / "source")
        alias = root / ".agents/skills/test-linkedin"
        with self.assertRaises(InstallError):
            fingerprint(root)
        with self.assertRaises(InstallError):
            snapshot(root, "codex", local=False)
        for target in ("missing", "test-linkedin", "../../skills/linkedin", str(self.base)):
            with self.subTest(target=target):
                alias.unlink()
                alias.symlink_to(target)
                with self.assertRaises(InstallError):
                    snapshot(root, "codex", local=True)
        alias.unlink()
        alias.symlink_to("../../skills/test-linkedin")
        os.mkfifo(root / "skills/linkedin/pipe")
        with self.assertRaises(InstallError):
            snapshot(root, "codex", local=True)

    def test_required_hook_and_mcp_symlinks_rejected(self):
        for component in ("hooks", "mcpServers"):
            with self.subTest(component=component):
                root = linkedin(self.base / component)
                write(root / "component.json", {"hooks": {}} if component == "hooks" else {"mcpServers": {}})
                (root / "required.json").symlink_to("component.json")
                write(root / "plugin.json", {"name": "linkedin", "extensions": {"com.openai": {component: "./required.json"}}})
                if component == "mcpServers":
                    (root / "mcp.json").unlink()
                    (root / "mcp.json").symlink_to("component.json")
                with self.assertRaises(InstallError):
                    installer.local_preflight(self.args("--local", str(root)), LayoutNative(self.base))

    def test_retarget_during_native_install_reports_source_changed(self):
        root = linkedin(self.base / "source")
        native = LayoutNative(self.base)
        original = native.install
        def changed(*args, **kwargs):
            result = original(*args, **kwargs)
            alias = root / ".agents/skills/test-linkedin"
            alias.unlink()
            alias.symlink_to("../../skills/linkedin")
            return result
        with patch.object(native, "install", side_effect=changed):
            result = installer.run(self.args("--local", str(root)), native)
        self.assertEqual(result["results"][0]["code"], "SOURCE_CHANGED")

    def test_unexpected_installed_discovery_directory_not_ignored(self):
        root = linkedin(self.base / "source")
        expected = snapshot(root, "codex", local=True)
        target = self.base / "copy"
        shutil.copytree(root, target, ignore=lambda p, names: [n for n in names if (Path(p) / n).is_symlink()])
        write(target / ".agents/skills/test-linkedin/unexpected", "not an alias")
        with self.assertRaises(InstallError) as caught:
            verify_installed(expected, target, "codex", local=True)
        self.assertEqual(caught.exception.code, "INSTALL_MISMATCH")

    def test_claude_manifest_not_shadowed_by_portable_metadata(self):
        root = linkedin(self.base / "source")
        data = json.loads((root / ".claude-plugin/plugin.json").read_text())
        data["mcpServers"] = {"claude-only": {"command": sys.executable}}
        write(root / ".claude-plugin/plugin.json", data)
        report = installer.component_report(LayoutNative(self.base, "claude"), "linkedin@linkedin-local", root)
        self.assertEqual(report["mcp_servers"], ["claude-only"])

    def test_falsey_invalid_skill_declarations_are_not_empty_lists(self):
        root = linkedin(self.base / "source")
        (root / "plugin.json").unlink()
        for invalid in (False, 0, {}):
            write(root / ".codex-plugin/plugin.json", {"name": "linkedin", "skills": invalid})
            with self.subTest(invalid=invalid), self.assertRaises(InstallError):
                installer.component_report(LayoutNative(self.base), "linkedin@linkedin-local", root)

    def test_other_required_components_cannot_use_discovery_aliases(self):
        for field in ("onboardingSkill", "apps", "mcp", "hook"):
            with self.subTest(field=field):
                root = linkedin(self.base / field)
                write(root / "skills/test-linkedin/server.py", "raise SystemExit('must not run')")
                write(root / "skills/test-linkedin/apps.json", {})
                if field in {"onboardingSkill", "apps"}:
                    filename = "SKILL.md" if field == "onboardingSkill" else "apps.json"
                    write(root / "plugin.json", {"name": "linkedin", "extensions": {"com.openai": {field: f"./.agents/skills/test-linkedin/{filename}"}}})
                elif field == "mcp":
                    write(root / "mcp.json", {"mcpServers": {"fixture": {"command": "${PLUGIN_ROOT}/.agents/skills/test-linkedin/server.py"}}})
                else:
                    write(root / "hooks/hooks.json", {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": 'python3 "${PLUGIN_ROOT}/.agents/skills/test-linkedin/server.py"'}]}]}})
                with self.assertRaises(InstallError):
                    installer.local_preflight(self.args("--local", str(root)), LayoutNative(self.base))

    def test_alias_traversal_and_shell_quote_concatenation_are_rejected(self):
        root = linkedin(self.base / "source")
        commands = ['python3 "${PLUGIN_ROOT}"/.agents/skills/test-linkedin/server.py',
                    '${PLUGIN_ROOT}/.agents/skills/test-linkedin/../linkedin/server.py',
                    'python3 .agents/skills/test-linkedin/server.py']
        for command in commands:
            with self.subTest(command=command):
                write(root / "hooks/hooks.json", {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": command}]}]}})
                with self.assertRaises(InstallError):
                    installer.local_preflight(self.args("--local", str(root)), LayoutNative(self.base))

    def test_suppressed_default_components_remain_ignored(self):
        root = linkedin(self.base / "source")
        (root / "plugin.json").unlink()
        write(root / ".codex-plugin/plugin.json", {"name": "linkedin", "hooks": [], "mcpServers": {}})
        write(root / "hooks/hooks.json", "disabled non-JSON data")
        write(root / ".mcp.json", "disabled non-JSON data")
        installer.local_preflight(self.args("--local", str(root)), LayoutNative(self.base))


if __name__ == "__main__":
    unittest.main()
