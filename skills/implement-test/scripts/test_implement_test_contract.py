#!/usr/bin/env python3

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class ContractTests(unittest.TestCase):
    def test_commit_links_to_the_registered_contribution_procedure(self):
        # A repository integration check. Commit is outside the standalone catalog.
        reference = ROOT.parent / "commit/references/implement-local.md"
        cleanup = ROOT.parent / "implement/references/worktree-cleanup.md"
        self.assertIn("](../../commit/references/implement-local.md)", cleanup.read_text())
        self.assertIn(
            "](../../implement/references/worktree-cleanup.md"
            "#stale-registered-contribution-followed-by-current-base-integration)",
            reference.read_text(),
        )

    def test_docs_separate_source_checks_from_historical_native_evidence(self):
        for name in ("SKILL.md", "README.md", "references/verification-checklist.md"):
            with self.subTest(name=name):
                text = " ".join((ROOT / name).read_text().split())
                self.assertIn("source", text.lower())
                self.assertIn("NOT_RUN", text)
                self.assertIn("preflight", text)
                self.assertIn("historical", text.lower())
        readme = (ROOT / "README.md").read_text()
        self.assertIn("explicit local source closure", readme)
        self.assertIn("private heartbeat reference", readme)
        self.assertIn("refuses", readme)
        self.assertIn("overwrite an existing file", readme)
        live = (ROOT / "references/live-app-test.md").read_text()
        self.assertIn("Historical reference only", live.split("## Ownership model", 1)[0])
        self.assertIn("source PASS", live.split("## Ownership model", 1)[0])

    def test_modes_and_explicit_policy(self) -> None:
        import re

        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        metadata = (ROOT / "agents/openai.yaml").read_text(encoding="utf-8")
        commands = re.findall(r"(?m)^\$implement-test[^\n]*$", skill)
        self.assertEqual(commands, ["$implement-test", "$implement-test --destroy",
                                    "$implement-test -h", "$implement-test --help"])
        self.assertIn("disable-model-invocation: true", skill)
        self.assertIn("allow_implicit_invocation: false", metadata)
        self.assertIn("Reject --create and --keep before mutation", metadata)
        self.assertIn("existing historical fixture", metadata)
        self.assertIn("Reject unknown flags", skill)
        self.assertIn("before mutation", " ".join(skill.split()))
        self.assertIn("does not modify a real project", skill)


    def test_referenced_files_exist(self) -> None:
        for relative in (
            "references/verification-checklist.md",
            "references/live-app-test.md",
            "assets/app-objective.md.template",
            "assets/live-results.schema.json",
            "scripts/verify_implement.py",
            "scripts/implement_lifecycle.py",
            "scripts/collect_live_evidence.py",
        ):
            self.assertTrue((ROOT / relative).is_file(), relative)

    def test_app_objective_keeps_required_managed_sections(self) -> None:
        prompt = (ROOT / "assets" / "app-objective.md.template").read_text(
            encoding="utf-8"
        )
        for heading in (
            "## Ask",
            "## Outcome",
            "## Acceptance criteria",
            "## Verification",
        ):
            self.assertIn(heading, prompt)
        for contract in (
            "Docker assigns the",
            "database, user, and disposable local password `task_test`",
            "`tasks` table",
            "exactly `postgres:16-alpine`",
            "Do not set `container_name`",
            "The verifier owns the later fresh-session public continuation",
            "Do not invoke continuation or spawn a",
        ):
            self.assertIn(contract, prompt)

    def test_live_reference_defines_self_contained_task_contracts(self) -> None:
        live = (ROOT / "references" / "live-app-test.md").read_text(encoding="utf-8")
        for contract in (
            "serve and expose container port 80",
            "PostgreSQL service `db`",
            "without relying on a bind mount",
            "`postgres:16-alpine`",
            "one shared labelled network",
            "long-form object-map syntax",
            "list syntax is not",
            "no API/database host ports",
            "Reject planning before dispatch",
        ):
            self.assertIn(contract, live)


if __name__ == "__main__":
    unittest.main()
