#!/usr/bin/env python3
"""Public Implement instruction checks, independent of SDLC and managed-worktree engines."""

import importlib.util
import json
from pathlib import Path
import re
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
VERIFIER = ROOT.parent / "implement-test/scripts/verify_implement.py"
_spec = importlib.util.spec_from_file_location("implement_public_verifier", VERIFIER)
_verifier = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_verifier)
contract = _verifier.contract


class ImplementContractTests(unittest.TestCase):
    def test_public_interface_and_explicit_policy(self):
        self.assertEqual(contract(ROOT)[0], "PASS")

    def test_help_is_report_only(self):
        content = (ROOT / "SKILL.md").read_text()
        help_body = " ".join(
            content.split("## Help\n", 1)[1].split("\n## ", 1)[0].split()
        )
        self.assertIn("return concise help and stop before", help_body)
        self.assertIn(
            "help is report-only: do not call any additional tools", help_body
        )
        self.assertIn("inspect project state, or modify files", help_body)
        self.assertIn("No additional public flags", help_body)

    def test_ordinary_procedure_has_no_shared_sdlc_reference(self):
        skill = (ROOT / "SKILL.md").read_text()
        loop = (ROOT / "references/implementation-loop.md").read_text()
        self.assertIn("references/implementation-loop.md", skill)
        for text in (skill, loop, (ROOT / "README.md").read_text()):
            self.assertIn("current", text)
            self.assertIn("checkout", text)
            self.assertNotIn("lead-workflow.md", text)
            self.assertNotIn("objective-contract.md", text)
            self.assertNotIn("workflow_local.py", text)
            self.assertNotIn("local-workflow/plan-v1", text)
        self.assertIn("no new procedure artifact as an admission requirement", loop)
        self.assertIn("never invent a default retry budget", loop)

    def test_workers_and_existing_authority_remain_bounded(self):
        skill = (ROOT / "SKILL.md").read_text()
        for phrase in (
            "Native workers are optional",
            "soft ceiling of eight",
            "stricter host, scope and resource limits",
            "explicit limits",
            "Native Git worktree creation for isolation is part of Implement",
            "code-review",
            "align",
        ):
            self.assertIn(phrase, skill)
        self.assertIn("Do not reset, stash, switch or absorb unrelated work", skill)

    def test_session_actions_have_no_execution_service(self):
        content = (ROOT / "SKILL.md").read_text()
        self.assertIn("actions are instructions for the current agent", content)
        self.assertIn("`status` reports observed progress", content)
        self.assertIn("without starting work", content)
        self.assertIn("exact owned work", content)
        self.assertIn("Progress hooks are report-only", content)
        self.assertIn("separate Codex heartbeat", content)
        self.assertIn("authentication and security guards remain enforced", content)

    def test_heartbeat_is_private_and_preserves_lifecycle_boundaries(self):
        content = " ".join(
            (ROOT / "references/dispatch-heartbeat.md").read_text().split()
        )
        for action in (
            "status",
            "start --expected-epoch <observed-epoch>",
            "review-ack --generation <generation> --token <pending-token>",
            "stop --generation <generation>",
        ):
            self.assertIn(action, content)
        for boundary in (
            "No public command or flag is added",
            "only after that review and its dispatch decision",
            "Compaction leaves the existing generation and timer owner unchanged",
            "Explicit start/continue is required after startup/resume",
            "an idle conversation is not woken",
            "unregistered and unsupported",
            "A heartbeat review does not by itself require a full report",
        ):
            self.assertIn(boundary, content)

    def test_bad_public_commands_and_missing_documents_fail(self):
        with tempfile.TemporaryDirectory() as temporary:
            candidate = Path(temporary) / "implement"
            (candidate / "agents").mkdir(parents=True)
            (candidate / "agents/openai.yaml").write_text(
                (ROOT / "agents/openai.yaml").read_text()
            )
            original = (ROOT / "SKILL.md").read_text()
            for action in ("workspace", "run", "integrate", "remove", "--resume"):
                with self.subTest(action=action):
                    (candidate / "SKILL.md").write_text(
                        original + f"\nUse `$implement {action}`.\n"
                    )
                    self.assertEqual(contract(candidate)[0], "FAIL")
            (candidate / "SKILL.md").unlink()
            self.assertEqual(contract(candidate)[0], "FAIL")

    def test_evals_cover_direct_coding_and_real_limits(self):
        value = json.loads((ROOT / "evals/evals.json").read_text())
        self.assertEqual(value["skill_name"], "implement")
        cases = value["evals"]
        self.assertEqual(len({case["id"] for case in cases}), len(cases))
        self.assertTrue(all(case["prompt"] and case["assertions"] for case in cases))
        combined = json.dumps(cases)
        self.assertIn("human checkout", combined)
        self.assertIn("invent", combined)
        self.assertIn("status", combined)

    def test_local_markdown_links_resolve(self):
        for relative in (
            "SKILL.md",
            "README.md",
            "references/implementation-loop.md",
            "references/checkpoint-handoff.md",
            "references/dispatch-heartbeat.md",
        ):
            path = ROOT / relative
            for target in re.findall(r"\[[^\]]+\]\(([^)]+)\)", path.read_text()):
                if "://" not in target and not target.startswith("#"):
                    self.assertTrue(
                        (path.parent / target.split("#", 1)[0]).is_file(), target
                    )


if __name__ == "__main__":
    unittest.main()
