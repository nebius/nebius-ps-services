"""Real scoped installs from registered worktrees, only in disposable homes."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SKILLS = Path(__file__).resolve().parents[2]
HELPER = SKILLS / "install-plugins/scripts/plugin_source.py"


class InstallerSourceIdentityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="installer-worktree-identity-")
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.primary = self.base / "primary"
        self.primary.mkdir()
        self.catalog = self.primary / "skills"
        self.catalog.mkdir()
        helper = (
            self.catalog
            / "install-plugins/scripts/plugin_source.py"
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
