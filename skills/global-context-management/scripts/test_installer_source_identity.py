"""Real scoped installs from registered worktrees, only in disposable homes."""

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


SKILLS = Path(__file__).resolve().parents[2]
HELPER = SKILLS / "global-context-management/scripts/installer_source_identity.py"


class InstallerSourceIdentityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="installer-worktree-identity-")
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.primary = self.base / "primary"
        self.primary.mkdir()
        self.catalog = self.primary / "skills"
        self.catalog.mkdir()
        shutil.copy2(SKILLS / "install-skills.sh", self.catalog / "install-skills.sh")
        helper = (
            self.catalog
            / "global-context-management/scripts/installer_source_identity.py"
        )
        helper.parent.mkdir(parents=True)
        shutil.copy2(HELPER, helper)
        self.skill = self.catalog / "chosen"
        self.skill.mkdir()
        (self.skill / "SKILL.md").write_text("---\nname: chosen\n---\n# Fixture\n")
        (self.skill / "value.txt").write_text("original\n")
        self.env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("GIT_", "CODEX_", "CLAUDE_", "SKILLS_"))
        }
        self.env.update(
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_CONFIG_NOSYSTEM="1",
            GIT_OPTIONAL_LOCKS="0",
            PYTHONDONTWRITEBYTECODE="1",
        )
        self.git(self.primary, "init", "-b", "main")
        self.git(self.primary, "add", "-A")
        self.git(
            self.primary,
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-m",
            "Fixture",
        )
        self.linked = self.base / "linked"
        self.git(self.primary, "worktree", "add", "-b", "candidate", str(self.linked))

    def git(self, root, *args):
        result = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(root), *args],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def inspect(self, path, *, env=None):
        return subprocess.run(
            [sys.executable, "-B", str(HELPER), "canonical-source", str(path)],
            env=self.env if env is None else env,
            capture_output=True,
            text=True,
            timeout=20,
        )

    def install(
        self, source, host="codex", *, selected=True, names=("chosen",), extra_env=None
    ):
        home = self.base / host
        home.mkdir(exist_ok=True, mode=0o700)
        destination = home / "skills"
        env = {**self.env, "CODEX_HOME": str(home), "CLAUDE_CONFIG_DIR": str(home)}
        env.update(extra_env or {})
        command = ["bash", str(self.catalog / "install-skills.sh"), "--agent", host]
        if selected:
            for name in names:
                command += ["--skill", name]
        return subprocess.run(
            command + [str(source), str(destination)],
            cwd=self.primary,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def snapshot(self, path):
        return {
            p.relative_to(path).as_posix(): (
                p.stat().st_mode & 0o777,
                hashlib.sha256(p.read_bytes()).hexdigest(),
            )
            for p in path.rglob("*")
            if p.is_file()
        }

    def test_both_host_worktree_upgrade_retains_canonical_owner_and_repeat_parity(self):
        source = self.linked / "skills"
        (source / "chosen/value.txt").write_text("candidate\n")
        for host in ("codex", "claude"):
            with self.subTest(host=host):
                self.assertEqual(self.install(self.catalog, host).returncode, 0)
                destination = self.base / host / "skills/chosen"
                marker = (destination / ".install-source-id").read_bytes()
                result = self.install(source, host)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((destination / "value.txt").read_text(), "candidate\n")
                self.assertEqual(
                    (destination / ".install-source-id").read_bytes(), marker
                )
                before = self.snapshot(self.base / host)
                result = self.install(source, host)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("unchanged: 1", result.stdout)
                self.assertEqual(self.snapshot(self.base / host), before)

    def test_existing_single_skill_canonical_owner_accepts_same_catalog_scope(self):
        initial = self.install(self.skill, selected=False)
        self.assertEqual(initial.returncode, 0, initial.stderr)
        result = self.install(self.linked / "skills")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_native_relative_registration_preserves_exact_owner(self):
        relative = self.base / "relative"
        self.git(
            self.primary,
            "worktree",
            "add",
            "--relative-paths",
            "-b",
            "relative",
            str(relative),
        )
        (relative / "skills/chosen/value.txt").write_text("relative candidate\n")
        for host in ("codex", "claude"):
            with self.subTest(host=host):
                initial = self.install(self.catalog, host)
                self.assertEqual(initial.returncode, 0, initial.stderr)
                result = self.install(relative / "skills", host)
                self.assertEqual(result.returncode, 0, result.stderr)
                destination = self.base / host / "skills/chosen"
                self.assertEqual(
                    (destination / "value.txt").read_text(), "relative candidate\n"
                )
                self.assertEqual(
                    (destination / ".install-source-id").read_text(),
                    f"local:{self.catalog}\n",
                )
        gitdir = Path(self.git(relative, "rev-parse", "--absolute-git-dir"))
        (gitdir / "gitdir").write_text("../../../../forged/.git\n")
        self.assertNotEqual(self.inspect(relative / "skills").returncode, 0)

    def test_new_worktree_only_single_skill_has_durable_identity_without_primary_writes(
        self,
    ):
        source = self.linked / "skills/new-skill"
        source.mkdir()
        (source / "SKILL.md").write_text("---\nname: new-skill\n---\n# New fixture\n")
        for host in ("codex", "claude"):
            with self.subTest(host=host):
                for _ in range(2):
                    result = self.install(source, host, selected=False)
                    self.assertEqual(result.returncode, 0, result.stderr)
                result = self.install(
                    self.linked / "skills", host, names=("new-skill",)
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                marker = self.base / host / "skills/new-skill/.install-source-id"
                self.assertEqual(marker.read_text(), f"local:{self.catalog}\n")
                self.assertFalse((self.catalog / "new-skill").exists())

    def test_full_implement_closure_upgrades_both_disposable_hosts(self):
        names = (
            "implement",
            "global-context-management",
            "maintain-project-specs",
            "align",
            "code-review",
            "apply-security",
            "linter",
        )
        resources = [f"{name}/SKILL.md" for name in names] + [
            "implement/references/implementation-loop.md",
            "global-context-management/references/agent-hosts.md",
            "global-context-management/references/host-memory.md",
            *[
                f"global-context-management/scripts/{name}.py"
                for name in (
                    "host_memory",
                    "host_load",
                    "agent_runtime",
                    "hook_runtime",
                    "trusted_runtime",
                    "task_state_permissions",
                    "git_environment",
                    "preflight_hook_support",
                )
            ],
        ]
        for root in (self.catalog, self.linked / "skills"):
            for name in resources:
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(SKILLS / name, target)
            shutil.copytree(
                SKILLS / "maintain-project-specs/assets",
                root / "maintain-project-specs/assets",
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
        (self.linked / "skills/implement/README.md").write_text(
            "candidate instruction fixture\n"
        )
        for host in ("codex", "claude"):
            with self.subTest(host=host):
                initial = self.install(self.catalog, host, names=names)
                self.assertEqual(initial.returncode, 0, initial.stderr)
                result = self.install(self.linked / "skills", host, names=names)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(
                    (self.base / host / "skills/implement/README.md").read_text(),
                    "candidate instruction fixture\n",
                )
                for name in names:
                    self.assertEqual(
                        (
                            self.base / host / f"skills/{name}/.install-source-id"
                        ).read_text(),
                        f"local:{self.catalog}\n",
                    )
                before = self.snapshot(self.base / host)
                self.assertEqual(
                    self.install(self.linked / "skills", host, names=names).returncode,
                    0,
                )
                self.assertEqual(self.snapshot(self.base / host), before)

    def test_registered_repair_guard_cannot_be_bypassed_with_git_relocation(self):
        self.assertEqual(self.install(self.catalog).returncode, 0)
        registry = self.primary / ".git/workflow-repairs"
        registry.mkdir()
        (registry / "retained.json").write_text(
            json.dumps({"checkout": str(self.linked)})
        )
        reader = self.catalog / "worktree/scripts/workflow_state.py"
        reader.parent.mkdir(parents=True)
        reader.write_text(
            "import json\ndef read(path):\n    return json.loads(path.read_text())\n"
        )
        before = self.snapshot(self.base / "codex")
        result = self.install(
            self.linked / "skills",
            extra_env={
                "GIT_DIR": str(self.base / "missing"),
                "GIT_WORK_TREE": str(self.base / "foreign"),
            },
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            "Registered run repairs must use --build-runtime-bundle", result.stderr
        )
        self.assertEqual(self.snapshot(self.base / "codex"), before)

    def test_unrelated_repository_cannot_replace_managed_destination(self):
        self.assertEqual(self.install(self.catalog).returncode, 0)
        unrelated = self.base / "unrelated"
        shutil.copytree(self.catalog, unrelated / "skills")
        self.git(unrelated, "init", "-b", "main")
        before = self.snapshot(self.base / "codex")
        result = self.install(unrelated / "skills")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.snapshot(self.base / "codex"), before)

    def test_same_common_directory_different_catalog_scope_is_refused(self):
        self.assertEqual(self.install(self.catalog).returncode, 0)
        for root in (self.primary, self.linked):
            shutil.copytree(root / "skills/chosen", root / "other/chosen")
        before = self.snapshot(self.base / "codex")
        result = self.install(self.linked / "other")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.snapshot(self.base / "codex"), before)

    def test_unmanaged_destination_remains_refused(self):
        destination = self.base / "codex/skills/chosen"
        destination.mkdir(parents=True)
        (destination / "SKILL.md").write_text("unmanaged\n")
        before = self.snapshot(self.base / "codex")
        result = self.install(self.linked / "skills")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.snapshot(self.base / "codex"), before)

    def test_forged_unregistered_git_indirection_is_refused(self):
        forged = self.base / "forged"
        shutil.copytree(self.linked / "skills", forged / "skills")
        shutil.copy2(self.linked / ".git", forged / ".git")
        self.assertNotEqual(self.inspect(forged / "skills").returncode, 0)

    def test_forged_reciprocal_registration_is_refused(self):
        gitdir = Path(self.git(self.linked, "rev-parse", "--absolute-git-dir"))
        (gitdir / "gitdir").write_text(str(self.base / "forged/.git") + "\n")
        self.assertNotEqual(self.inspect(self.linked / "skills").returncode, 0)

    def test_missing_or_unsafe_source_and_primary_roots_are_refused(self):
        self.assertNotEqual(self.inspect(self.linked / "missing").returncode, 0)
        alias = self.base / "alias"
        alias.symlink_to(self.linked, target_is_directory=True)
        self.assertNotEqual(self.inspect(alias / "skills").returncode, 0)
        self.primary.chmod(0o777)
        self.assertNotEqual(self.inspect(self.linked / "skills").returncode, 0)
        self.primary.chmod(0o755)
        self.primary.rename(self.base / "moved-primary")
        self.assertNotEqual(self.inspect(self.linked / "skills").returncode, 0)

    def test_git_relocation_environment_does_not_substitute_identity(self):
        env = {
            **self.env,
            "GIT_DIR": str(self.primary / ".git"),
            "GIT_WORK_TREE": str(self.primary),
            "GIT_COMMON_DIR": str(self.base / "foreign"),
        }
        result = self.inspect(self.linked / "skills", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), str(self.catalog))

    def test_non_git_catalog_keeps_its_physical_identity(self):
        plain = self.base / "plain"
        plain.mkdir()
        result = self.inspect(plain)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), str(plain))


if __name__ == "__main__":
    unittest.main()
