"""Offline packaging convergence, scope and preservation tests."""
from pathlib import Path
import json
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import plugin_packaging as packaging


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value) if isinstance(value, dict) else value)
    return path


class PackagingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="plugin-packaging-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve() / "example"
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        write(self.root / "skills/hello/SKILL.md", "---\nname: hello\ndescription: Fixture.\n---\n")

    def plan(self):
        return packaging.inspect(self.root, owner="Fixture maintainers")

    def files(self):
        return {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*")
                if p.is_file() and ".git" not in p.parts}

    def test_create_inspect_is_read_only_and_repeat_is_byte_identical(self):
        before = self.files()
        plan = self.plan()
        self.assertEqual(self.files(), before)
        self.assertEqual(len(plan.changes), 4)
        self.assertEqual(packaging.apply(plan)["status"], "created")
        first = self.files()
        modes = {p: p.stat().st_mtime_ns for p in plan.changes}
        second = self.plan()
        self.assertEqual(second.report()["status"], "unchanged")
        packaging.apply(second)
        self.assertEqual(self.files(), first)
        self.assertEqual(modes, {p: p.stat().st_mtime_ns for p in plan.changes})
        self.assertEqual(json.loads(first["plugin.json"])["version"], "0.1.0")

    def test_owner_required_before_any_write_and_repository_author_used(self):
        before = self.files()
        with self.assertRaises(packaging.PackagingError) as caught:
            packaging.inspect(self.root)
        self.assertEqual(caught.exception.code, "OWNER_REQUIRED")
        self.assertEqual(before, self.files())
        write(self.root / "pyproject.toml", '[project]\nauthors = [{name = "Declared owner"}]\n')
        plan = packaging.inspect(self.root)
        packaging.apply(plan)
        self.assertEqual(json.loads((self.root / ".claude-plugin/marketplace.json").read_text())["owner"]["name"], "Declared owner")

    def test_narrow_scope_and_symlink_metadata_are_rejected(self):
        with self.assertRaises(packaging.PackagingError) as caught:
            packaging.inspect(self.root / "skills/hello", owner="Fixture")
        self.assertEqual(caught.exception.code, "REPOSITORY_SCOPE_REQUIRED")
        write(self.root / "other.json", {"name": "example"})
        (self.root / "plugin.json").symlink_to("other.json")
        with self.assertRaises(packaging.PackagingError) as caught:
            self.plan()
        self.assertEqual(caught.exception.code, "UNSAFE_PATH")

    def test_flat_layout_proposes_move_without_writing(self):
        (self.root / "skills/hello").rename(self.root / "hello")
        before = self.files()
        with self.assertRaises(packaging.PackagingError) as caught:
            self.plan()
        self.assertEqual(caught.exception.code, "LAYOUT_REVIEW_REQUIRED")
        self.assertIn("hello -> skills/hello", str(caught.exception))
        self.assertEqual(before, self.files())

    def test_preserve_existing_flat_native_manifests(self):
        (self.root / "skills/hello").rename(self.root / "hello")
        for host in ("codex", "claude"):
            write(self.root / f".{host}-plugin/plugin.json", {"name": "existing", "skills": "./", "version": "8.0.0", "custom": {"keep": True}})
        packaging.apply(self.plan())
        self.assertFalse((self.root / "plugin.json").exists())
        self.assertEqual(self.plan().changes, {})
        self.assertEqual(json.loads((self.root / ".codex-plugin/plugin.json").read_text())["custom"], {"keep": True})

    def test_partial_metadata_preserves_bytes_unknown_fields_and_hooks(self):
        packaging.apply(self.plan())
        manifest = self.root / ".claude-plugin/plugin.json"
        value = json.loads(manifest.read_text())
        value.update(hooks={"Stop": []}, mcpServers={"inert": {"command": "do-not-execute"}}, custom={"sentinel": 3})
        write(manifest, value)
        before = manifest.read_bytes()
        (self.root / ".agents/plugins/marketplace.json").unlink()
        plan = self.plan()
        packaging.apply(plan)
        self.assertEqual(manifest.read_bytes(), before)
        self.assertEqual(self.plan().changes, {})

    def test_multiple_plugin_boundaries_and_remote_entries_preserved(self):
        for name in ("one", "two"):
            write(self.root / f"plugins/{name}/skills/hello/SKILL.md", "fixture")
            write(self.root / f"plugins/{name}/plugin.json", {"name": name, "version": "2.0.0"})
            write(self.root / f"plugins/{name}/.claude-plugin/plugin.json", {"name": name, "version": "2.0.0"})
        for host, path in (("codex", ".agents/plugins/marketplace.json"), ("claude", ".claude-plugin/marketplace.json")):
            entries = [{"name": n, "source": {"source": "local", "path": f"./plugins/{n}"} if host == "codex" else f"./plugins/{n}"} for n in ("one", "two")]
            entries.append({"name": "remote", "source": {"source": "github", "repo": "example/remote"}})
            write(self.root / path, {"name": "existing-market", "owner": {"name": "Fixture"}, "plugins": entries, "custom": "preserve"})
        before = self.files()
        plan = self.plan()
        self.assertEqual(plan.changes, {})
        self.assertEqual(plan.plugins, ["one", "two"])
        self.assertEqual(before, self.files())

    def test_conflicting_identity_versions_and_duplicates_fail(self):
        packaging.apply(self.plan())
        path = self.root / ".claude-plugin/plugin.json"
        original = json.loads(path.read_text())
        for field, value in (("name", "different"), ("version", "2.0.0")):
            write(path, {**original, field: value})
            with self.assertRaises(packaging.PackagingError):
                self.plan()
        write(path, original)
        catalog = self.root / ".claude-plugin/marketplace.json"
        value = json.loads(catalog.read_text())
        value["plugins"] *= 2
        write(catalog, value)
        with self.assertRaises(packaging.PackagingError):
            self.plan()

    def test_concurrent_edit_before_apply_preserved(self):
        plan = self.plan()
        write(self.root / "plugin.json", {"name": "concurrent"})
        with self.assertRaises(packaging.PackagingError) as caught:
            packaging.apply(plan)
        self.assertEqual(caught.exception.code, "SOURCE_CHANGED")
        self.assertEqual(json.loads((self.root / "plugin.json").read_text())["name"], "concurrent")
        self.assertFalse((self.root / ".agents").exists())

    def test_partial_failure_rolls_back_only_owned_outputs(self):
        plan = self.plan()
        before = self.files()
        original = packaging.replace
        calls = []
        def fail_second(*args, **kwargs):
            calls.append(args[0])
            if len(calls) == 2:
                raise OSError("injected write failure")
            return original(*args, **kwargs)
        with patch.object(packaging, "replace", side_effect=fail_second):
            with self.assertRaises(OSError):
                packaging.apply(plan)
        self.assertEqual(before, self.files())
        self.assertFalse((self.root / ".claude-plugin").exists())

    def test_concurrent_edit_during_apply_is_not_rolled_back(self):
        plan = self.plan()
        original = packaging.replace
        def changed(path, data, expected, **kwargs):
            original(path, data, expected, **kwargs)
            write(path, {"name": "concurrent"})
        with patch.object(packaging, "replace", side_effect=changed):
            with self.assertRaises(packaging.PackagingError) as caught:
                packaging.apply(plan)
        self.assertEqual(caught.exception.code, "RECOVERY_REQUIRED")
        self.assertEqual(json.loads((self.root / "plugin.json").read_text())["name"], "concurrent")

    def test_missing_host_config_does_not_drop_mcp(self):
        write(self.root / "plugin.json", {"name": "example"})
        write(self.root / "mcp.json", {"mcpServers": {"fixture": {"command": "never-run"}}})
        with self.assertRaises(packaging.PackagingError) as caught:
            self.plan()
        self.assertEqual(caught.exception.code, "HOST_CONFIGURATION_REQUIRED")
        self.assertFalse((self.root / ".claude-plugin").exists())

    def test_missing_host_config_preserves_codex_overlay_requirements(self):
        write(self.root / "plugin.json", {"name": "example"})
        for fields in ({"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "never-run"}]}]}},
                       {"apps": "./.app.json"}, {"onboardingSkill": "./skills/hello/SKILL.md"}):
            with self.subTest(fields=fields):
                write(self.root / ".codex-plugin/plugin.json", {"name": "example", **fields})
                before = self.files()
                with self.assertRaises(packaging.PackagingError) as caught:
                    self.plan()
                self.assertEqual(caught.exception.code, "HOST_CONFIGURATION_REQUIRED")
                self.assertEqual(self.files(), before)

    def test_missing_host_cannot_broaden_custom_skill_selection(self):
        write(self.root / "selected/chosen/SKILL.md", "fixture")
        write(self.root / ".codex-plugin/plugin.json", {"name": "example", "skills": "./selected"})
        before = self.files()
        with self.assertRaises(packaging.PackagingError) as caught:
            self.plan()
        self.assertEqual(caught.exception.code, "HOST_CONFIGURATION_REQUIRED")
        self.assertEqual(self.files(), before)

    def test_missing_host_preserves_selection_including_default_skills(self):
        write(self.root / "selected/chosen/SKILL.md", "fixture")
        selected = ["./selected", "./skills/hello"]
        write(self.root / ".codex-plugin/plugin.json", {"name": "example", "skills": selected})
        packaging.apply(self.plan())
        self.assertEqual(json.loads((self.root / ".claude-plugin/plugin.json").read_text())["skills"], selected)
        self.assertEqual(self.plan().changes, {})

    def test_portable_default_discovery_does_not_copy_ignored_skill_paths(self):
        write(self.root / "selected/chosen/SKILL.md", "fixture")
        write(self.root / "plugin.json", {"name": "example", "skills": "./selected"})
        packaging.apply(self.plan())
        self.assertNotIn("skills", json.loads((self.root / ".claude-plugin/plugin.json").read_text()))
        self.assertEqual(self.plan().changes, {})

    def test_new_codex_fallback_cannot_omit_claude_default_skills(self):
        write(self.root / "selected/chosen/SKILL.md", "fixture")
        write(self.root / ".claude-plugin/plugin.json", {"name": "example", "skills": "./selected"})
        before = self.files()
        with self.assertRaises(packaging.PackagingError) as caught:
            self.plan()
        self.assertEqual(caught.exception.code, "HOST_CONFIGURATION_REQUIRED")
        self.assertEqual(self.files(), before)
        # An existing Codex mapping remains authoritative, even if the hosts
        # intentionally select different skills. Preparation does not widen it.
        write(self.root / ".agents/plugins/marketplace.json", {"name": "example-local", "plugins": [
            {"name": "example", "source": {"source": "local", "path": "./"}}]})
        packaging.apply(self.plan())
        self.assertFalse((self.root / "plugin.json").exists())
        self.assertEqual(self.plan().changes, {})

    def test_new_codex_fallback_preserves_equivalent_skill_selection(self):
        write(self.root / "selected/chosen/SKILL.md", "fixture")
        write(self.root / ".claude-plugin/plugin.json", {"name": "example", "skills": ["./selected", "./skills"]})
        packaging.apply(self.plan())
        self.assertFalse((self.root / "plugin.json").exists())
        self.assertEqual(self.plan().changes, {})

    def test_link_and_hardlink_skill_resources_rejected(self):
        path = self.root / "skills/hello/SKILL.md"
        original = path.read_bytes()
        path.unlink()
        source = write(self.root / "source.md", original.decode())
        os.link(source, path)
        with self.assertRaises(packaging.PackagingError):
            self.plan()

    def test_invalid_existing_metadata_not_propagated(self):
        for fields in ({"version": 7}, {"description": 3}, {"skills": False}, {"author": []}):
            with self.subTest(fields=fields):
                write(self.root / "plugin.json", {"name": "example", **fields})
                with self.assertRaises(packaging.PackagingError):
                    self.plan()

    def test_post_publication_fsync_failure_is_rolled_back(self):
        plan = self.plan()
        before = self.files()
        original = os.fsync
        calls = []
        def fail_directory(fd):
            calls.append(fd)
            if len(calls) == 2:
                raise OSError("injected directory fsync failure")
            return original(fd)
        with patch.object(packaging.os, "fsync", side_effect=fail_directory):
            with self.assertRaises(OSError):
                packaging.apply(plan)
        self.assertEqual(self.files(), before)

    def test_missing_or_linked_custom_skill_directory_is_not_propagated(self):
        write(self.root / ".codex-plugin/plugin.json", {"name": "example", "skills": "./selected"})
        with self.assertRaises(packaging.PackagingError):
            self.plan()
        (self.root / "selected").symlink_to(self.root.parent, target_is_directory=True)
        with self.assertRaises(packaging.PackagingError) as caught:
            self.plan()
        self.assertEqual(caught.exception.code, "UNSAFE_PATH")

    def test_mixed_unpacked_layout_proposes_move_before_packaging(self):
        write(self.root / "other/SKILL.md", "fixture")
        before = self.files()
        with self.assertRaises(packaging.PackagingError) as caught:
            self.plan()
        self.assertEqual(caught.exception.code, "LAYOUT_REVIEW_REQUIRED")
        self.assertIn("other -> skills/other", str(caught.exception))
        self.assertEqual(self.files(), before)


if __name__ == "__main__":
    unittest.main()
