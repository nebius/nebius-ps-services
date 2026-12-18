"""Offline generated-region and readback regressions."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pr_description as pr


def view(body, node="pr-a"):
    return {"id": node, "body": body, "title": "Keep this title"}


class DescriptionTests(unittest.TestCase):
    def setUp(self):
        self.old = pr.compose("Old description")
        self.prior = view(self.old)

    def test_refresh_preserves_human_and_issue_bytes(self):
        prefix = "Résumé  \r\n\r\n"
        suffix = f"\n\n{pr.ISSUE_START}\nCloses org/repo#7\n{pr.ISSUE_END}\nPrivate test sentinel  \n"
        current = view(prefix + self.old + suffix)
        self.assertEqual(
            pr.compose("New", self.prior, current), prefix + pr.compose("New") + suffix
        )
        self.assertEqual(
            pr.compose("Old description", self.prior, current), current["body"]
        )

    def test_reject_changed_or_ambiguous_content(self):
        for body in (
            "",
            "Author text",
            self.old.replace("Old", "Edited"),
            self.old * 2,
            pr.END + pr.START,
            self.old + pr.ISSUE_START,
            pr.ISSUE_START + self.old + pr.ISSUE_END,
        ):
            with self.subTest(body=body), self.assertRaises(pr.Conflict):
                pr.compose("New", self.prior, view(body))

    def test_reject_wrong_pr_or_missing_proof(self):
        for previous, current in (
            (self.prior, view(self.old, "pr-b")),
            (None, self.prior),
            (self.prior, None),
        ):
            with self.assertRaises(pr.Conflict):
                pr.compose("New", previous, current)

    def test_reject_empty_or_reserved_draft(self):
        for draft in (" \n", self.old, pr.ISSUE_START, pr.ISSUE_END):
            with self.assertRaises(pr.Conflict):
                pr.compose(draft)


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.draft = "Fix `flag` and $value — sentinel"
        (self.root / "draft").write_text(self.draft)
        self.record = view(pr.compose(self.draft))
        for file in ("prior", "live"):
            (self.root / file).write_text(json.dumps(self.record))

    def invoke(self, *args, status=0):
        result = subprocess.run(
            [sys.executable, "-B", pr.__file__, *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, status, result.stderr)
        self.assertNotIn("sentinel", result.stdout + result.stderr)

    def test_private_exclusive_output(self):
        render = ["render", "--draft", "draft", "--output", "body"]
        self.invoke(*render)
        body = self.root / "body"
        self.assertEqual(body.stat().st_mode & 0o777, 0o600)
        self.assertEqual(body.read_text(), self.record["body"])
        self.invoke(*render, status=2)

    def test_readback_requires_exact_title_and_body(self):
        title = self.root / "title"
        body = self.root / "body"
        title.write_text(self.record["title"])
        body.write_text(self.record["body"])
        verify = [
            "verify",
            "--current",
            "prior",
            "--title-file",
            "title",
            "--body-file",
            "body",
        ]
        self.invoke(*verify)
        title.write_text("Changed")
        self.invoke(*verify, status=2)
        title.write_text(self.record["title"])
        body.write_text(self.record["body"] + "\n")
        self.invoke(*verify, status=2)
        body.write_text(self.record["body"])
        for invalid in ("sentinel", "null", "{}", '{"id": ""}'):
            (self.root / "prior").write_text(invalid)
            self.invoke(*verify, status=2)

    def refresh(self, current="live", status=0):
        self.invoke(
            "render",
            "--draft",
            "draft",
            "--output",
            "next",
            "--previous",
            "prior",
            "--current",
            current,
            status=status,
        )

    def test_reject_aliased_snapshots_and_stale_output_even_on_noop(self):
        self.refresh(current="prior", status=2)
        target = self.root / "next"
        target.write_text("Stale")
        self.refresh(status=2)
        self.assertEqual(target.read_text(), "Stale")

    def test_unchanged_skips_edit_and_repair_preserves_note(self):
        self.refresh()
        self.assertFalse((self.root / "next").exists())
        (self.root / "draft").write_text("Repaired")
        (self.root / "live").write_text(
            json.dumps(view("Note\n" + self.record["body"]))
        )
        self.refresh()
        self.assertEqual(
            (self.root / "next").read_text(), "Note\n" + pr.compose("Repaired")
        )


if __name__ == "__main__":
    unittest.main()
