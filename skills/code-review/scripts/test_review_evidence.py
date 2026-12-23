"""Exercise the actual Git and component boundaries independently of an agent."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1]
WIRING = SKILL / "evals/fixtures/wiring"


class ReviewEvidenceTest(unittest.TestCase):
    def test_quality_cases_and_inputs(self):
        cases = json.loads((SKILL / "evals/evals.json").read_text())["evals"]
        self.assertEqual([case["id"] for case in cases], list(range(1, 15)))
        for case in cases:
            with self.subTest(case=case["id"]):
                self.assertTrue(
                    case["prompt"] and case["assertions"] and case["expected_output"]
                )
                self.assertEqual(len(case["defects"]), len(set(case["defects"])))
                if case["id"] != 14:
                    self.assertEqual(case["fixture_policy"], "unchanged")
                for name in case["files"]:
                    self.assertTrue((SKILL / name).is_file())
                    self.assertTrue(
                        (SKILL / name)
                        .resolve()
                        .is_relative_to(SKILL / "evals/fixtures")
                    )

    def test_interaction_and_safe_repair_controls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "fixtures"
            shutil.copytree(SKILL / "evals/fixtures", root)

            def run(folder, *args):
                return subprocess.run(
                    [sys.executable, "-B", "-S", *args],
                    cwd=root / folder,
                    capture_output=True,
                    text=True,
                    timeout=10,
                    env={"PATH": os.environ["PATH"]},
                )

            original = run("wiring", "checks.py", "base", "real")
            self.assertEqual(original.returncode, 0, original.stderr)
            self.assertEqual(run("wiring", "checks.py", "base", "mock").returncode, 0)
            trim = run("wiring", "checks.py", "base", "trim")
            self.assertNotEqual(trim.returncode, 0)
            self.assertIn("AssertionError", trim.stderr)
            receipt = run(".", "-m", "consumer.receipt")
            self.assertNotEqual(receipt.returncode, 0)
            self.assertIn("TypeError: quote()", receipt.stderr)
            self.assertEqual(run("limit", "check.py", "before").returncode, 0)
            failure = run("limit", "check.py", "candidate")
            self.assertNotEqual(failure.returncode, 0)
            self.assertIn("assert accepts(3, 3)", failure.stderr)
            candidate = root / "limit/candidate.py"
            candidate.write_text(
                candidate.read_text().replace("size < maximum", "size <= maximum")
            )
            self.assertEqual(run("limit", "check.py", "candidate").returncode, 0)

    def test_untracked_whitespace_controls(self):
        cases = json.loads((SKILL / "evals/fixtures/untracked.json").read_text())
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(
                PATH=os.environ["PATH"],
                HOME=tmp,
                GIT_CONFIG_NOSYSTEM="1",
                GIT_CONFIG_GLOBAL=os.devnull,
            )

            def git(*args):
                return subprocess.run(
                    ["git", *args],
                    cwd=tmp,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )

            git("init", "-q", "--template=").check_returncode()
            target = Path(tmp) / "Dockerfile"
            target.write_text(cases["a"])
            git("add", "--intent-to-add", "--", ".").check_returncode()
            git("diff", "--check", "--", ".").check_returncode()
            target.write_text(cases["b"])
            check = git("diff", "--check", "--", ".")
            self.assertNotEqual(check.returncode, 0)
            self.assertIn("Dockerfile:1:", check.stdout)

    def test_validation_outside_git(self):
        for name in ("SKILL.md", "README.md", "references/quality-rubric.md"):
            with self.subTest(name=name):
                text = " ".join((SKILL / name).read_text().split())
                self.assertRegex(text, r"Outside Git[^.]*scoped file checks")
                self.assertIn("git diff --check", text)

    def test_review_contract(self):
        skill = " ".join((SKILL / "SKILL.md").read_text().split())
        rubric = " ".join((SKILL / "references/quality-rubric.md").read_text().split())
        steps = [
            "Establish intent",
            "Trace the affected path",
            "Challenge each material finding",
            "Complete the initial review before editing",
        ]
        for step in steps:
            self.assertIn(step, skill, msg=f"Missing step {step}")
        self.assertEqual(steps, sorted(steps, key=skill.index))
        for rule in (
            "Every validation result",
            "CR-001",
            "alternative considered",
            "read-only `$research`",
            "recommend `design`",
        ):
            self.assertIn(rule, skill, msg=f"Missing rule {rule}")
        for rule in (
            "git ls-files --stage -z",
            "unchanged callers",
            "persisted data",
            "actual caller and implementation",
            "counterevidence",
            "comparable measurements",
            "integration result",
            "interruption",
        ):
            self.assertIn(rule, rubric, msg=f"Missing evidence criterion {rule}")

    def test_index_and_checkout_disagree_in_both_directions(self):
        for staged, working in (("a", "b"), ("b", "a")):
            with self.subTest(staged=staged), tempfile.TemporaryDirectory() as tmp:
                self.exercise_versions(Path(tmp), staged, working)

    def exercise_versions(self, root, staged, working):
        repo = root / "repo"
        repo.mkdir()
        snapshot = root / "index"
        snapshot.mkdir()
        env = dict(
            PATH=os.environ["PATH"],
            HOME=str(root),
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_OPTIONAL_LOCKS="0",
        )

        def git(*args):
            return subprocess.run(
                ["git", *args],
                cwd=repo,
                env=env,
                check=True,
                capture_output=True,
                timeout=10,
            ).stdout

        git("init", "-q", "--template=")
        for name in ("verify.py", "checks.py"):
            (repo / name).write_bytes((WIRING / name).read_bytes())
        caller = repo / "caller.py"
        caller.write_bytes((WIRING / f"{staged}.py").read_bytes())
        git("add", "-A")
        caller.write_bytes((WIRING / f"{working}.py").read_bytes())

        index = repo / ".git/index"
        initial = index.read_bytes()
        entries = git("ls-files", "--stage", "-z")
        git("checkout-index", "--all", f"--prefix={snapshot}/")
        for location, version in ((snapshot, staged), (repo, working)):
            for mode in ("mock", "real", "trim"):
                check = subprocess.run(
                    [sys.executable, "-B", "-S", "checks.py", "caller", mode],
                    cwd=location,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                with self.subTest(version=version, location=location.name, mode=mode):
                    if mode != "mock" and version == "a":
                        self.assertEqual(check.returncode, 1)
                        self.assertIn(
                            "'Client' object has no attribute 'client'", check.stderr
                        )
                    else:
                        self.assertEqual(check.returncode, 0, check.stderr)
            self.assertEqual(
                (location / "caller.py").read_bytes(),
                (WIRING / f"{version}.py").read_bytes(),
            )
        self.assertEqual(git("ls-files", "--stage", "-z"), entries)
        self.assertEqual(index.read_bytes(), initial)


if __name__ == "__main__":
    unittest.main()
