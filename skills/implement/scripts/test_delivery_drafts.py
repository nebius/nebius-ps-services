"""Recovery from a private manifest, with no dependence on the original lane."""
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location("draft_tests", Path(__file__).with_name("delivery_drafts.py"))
drafts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(drafts)


class DraftTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "root"
        self.root.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.com")
        self.path = self.root / "item"
        self.path.write_text("original")
        self.git("add", "-A")
        self.git("commit", "-qm", "initial")
        tip = self.git("rev-parse", "HEAD")
        self.path.write_text("stage")
        self.git("add", "-A")
        self.path.write_text("draft")
        self.identity = {"common_dir": str(self.root / ".git"), "scope": "."}
        self.plan = {field: "reviewed" for field in drafts.FIELDS}
        self.plan.update(disposition="ready", inputs=["item"])
        self.source = dict(root=str(self.root), plan="first", head=tip, path="item",
                           index=self.git("ls-files", "--stage", "item").split("\t")[0],
                           sha256=drafts.sha(b"draft"))
        self.request = dict(plans={"first": self.plan}, sources=[self.source],
                            task="c" * 64, candidate=tip, reviewed_nonsecret=True)

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, text=True).strip()

    def prepare(self):
        return drafts.prepare(self.base, self.identity, self.root, self.request)

    def test_dedup_index_and_selective_reassessment(self):
        (self.root / "second").write_text("draft")
        self.request["sources"].append({**self.source, "path": "second", "index": "", "plan": "other"})
        self.request["plans"]["other"] = {**self.plan, "inputs": ["unrelated"]}
        key = self.prepare()
        manifest = drafts.verify(self.base, key, self.identity)
        self.assertEqual(len(manifest["entries"]), 3)
        self.assertEqual(len(manifest["blobs"]), 2)
        self.git("commit", "-qm", "changed dependency")
        self.assertEqual(drafts.assess(manifest, self.root, "HEAD"), {"first": "review", "other": "ready"})
        drafts.verify(self.base, key, self.identity, restore=self.base / "recovery")
        self.assertEqual((self.base / "recovery/1").read_text(), "stage")
        with self.assertRaises(FileExistsError):
            drafts.verify(self.base, key, self.identity, restore=self.base / "recovery")

    def test_repeated_bytes_count_towards_restore_limit_before_writes(self):
        (self.root / "second").write_text("draft")
        self.request["sources"].append({**self.source, "path": "second", "index": ""})
        key = self.prepare()
        target = self.base / "recovery"
        with mock.patch.object(drafts, "MAX_RESTORED_BYTES", 10):
            with self.assertRaisesRegex(ValueError, "restoration exceeds"):
                drafts.verify(self.base, key, self.identity, restore=target)
        self.assertFalse(target.exists())

    def test_retry_after_interrupted_archive_publication(self):
        replace = drafts.os.replace

        def interrupted(source, target):
            replace(source, target)
            raise OSError("interrupted after publication")

        with mock.patch.object(drafts.os, "replace", side_effect=interrupted):
            with self.assertRaisesRegex(OSError, "interrupted"):
                self.prepare()
        path, = self.base.glob("drafts-*.json")
        self.assertEqual(path.stat().st_nlink, 1)
        self.assertEqual(self.prepare(), drafts.sha(path.read_bytes()))
        path.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "archive changed"):
            self.prepare()
        self.assertEqual(path.read_bytes(), b"changed")

    def test_refuse_missing_review_changed_inputs_and_links(self):
        for value in (False, None, 1):
            with self.assertRaises(ValueError):
                drafts.prepare(self.base, self.identity, self.root, {**self.request, "reviewed_nonsecret": value})
        for field in ("owner", "steps", "decision", "acceptance"):
            previous, self.plan[field] = self.plan[field], ""
            with self.assertRaises(ValueError):
                self.prepare()
            self.plan[field] = previous
        for name in ("../item", "/tmp/absolute", ".git/config", "./item"):
            with self.assertRaises(ValueError):
                drafts.relative(name)
        self.path.write_text("different")
        with self.assertRaises(ValueError):
            self.prepare()
        self.path.unlink()
        self.path.symlink_to(self.root / ".git/HEAD")
        with self.assertRaises(ValueError):
            self.prepare()

    def test_refuse_damaged_content_unsafe_modes_and_foreign_binding(self):
        key = self.prepare()
        path = drafts.packet_path(self.base, key)
        with self.assertRaises(ValueError):
            drafts.verify(self.base, key, self.identity, task="d" * 64)
        obj = json.loads(path.read_bytes())
        obj["blobs"].clear()
        with self.assertRaises(ValueError):
            drafts.validate(obj, self.identity)
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            drafts.verify(self.base, key, self.identity)
        path.unlink()
        with self.assertRaises(OSError):
            drafts.verify(self.base, key, self.identity)
