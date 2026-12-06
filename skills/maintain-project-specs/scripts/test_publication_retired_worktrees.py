"""Retired publication scope follows authenticated native Git worktrees."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import unittest
from unittest import mock

from project_specs_lib import contracts, ownership, transaction
import test_project_specs_transaction as fixtures
from test_publication_independence import isolated_publish


class RetiredWorktreePublicationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ProjectSpecTransactionTestCase()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.project = self.fixture.project
        self.root = self.fixture.root
        self.linked = self.root / "linked"
        fixtures.git(self.project, "worktree", "add", "--detach", str(self.linked), "HEAD")
        shutil.copytree(self.project / "docs", self.linked / "docs")
        self.binding_path, self.retirement_path = ownership.paths(self.project)
        self.binding_path.parent.mkdir()
        self.binding = {
            "schema": ownership.BINDING_SCHEMA,
            "owner": "agentic-sdlc",
            "run_dir": str(self.root / "retained-run"),
            "execution_id": "SLICE-001",
            "selected_project": str(self.root / "old-execution-checkout"),
        }
        self.binding_bytes = json.dumps(self.binding).encode()
        self.record = {
            "schema": ownership.RETIREMENT_SCHEMA,
            "status": "retired",
            "project_root": str(self.project),
            "git_common_dir": str(self.binding_path.parent.parent),
            "binding_sha256": contracts.digest(self.binding_bytes),
            "binding": self.binding,
            "migration_receipt_sha256": "a" * 64,
            "migration_journal_sha256": "b" * 64,
            "excluded_worker_sessions": [hashlib.sha256(b"retired-worker").hexdigest()],
        }
        self.write_records(self.project)

    def write_records(self, project):
        binding, retirement = ownership.paths(project)
        binding.parent.mkdir(exist_ok=True)
        binding.write_bytes(self.binding_bytes)
        retirement.write_text(json.dumps(self.record))
        binding.chmod(0o600)
        retirement.chmod(0o600)

    def publish(self, project=None, **changes):
        project = project or self.linked
        arguments = {
            "expected_git_head": contracts._run_git(project, "rev-parse", "HEAD"),
            "expected_requirements_sha256": contracts.digest(self.fixture.old_requirements),
            "expected_design_sha256": contracts.digest(self.fixture.old_design),
            "operation_id": "retired-worktree-publication",
        }
        arguments.update(changes)
        return isolated_publish(
            self.root, project, self.fixture.candidate_requirements,
            self.fixture.candidate_design, **arguments,
        )

    def assert_originals(self, project):
        self.assertEqual((project / "docs/requirements.md").read_bytes(), self.fixture.old_requirements)
        self.assertEqual((project / "docs/design.md").read_bytes(), self.fixture.old_design)

    def assert_refused(self, project=None, **changes):
        project = project or self.linked
        code, result = self.publish(project, **changes)
        self.assertEqual(code, 2, result)
        self.assert_originals(project)
        return result

    def test_linked_publication_keeps_human_checkout_and_retirement_unchanged(self):
        before = self.binding_path.read_bytes(), self.retirement_path.read_bytes()
        code, result = self.publish()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["engine_modules"], [])
        self.assertNotIn("workflow_identity", result["receipt"])
        self.assert_originals(self.project)
        self.assertEqual((self.linked / "docs/design.md").read_bytes(), self.fixture.candidate_design)
        self.assertEqual((self.binding_path.read_bytes(), self.retirement_path.read_bytes()), before)

    def test_relative_linked_registration_publishes(self):
        relative = self.root / "relative"
        fixtures.git(self.project, "worktree", "add", "--relative-paths", "--detach", str(relative), "HEAD")
        shutil.copytree(self.project / "docs", relative / "docs")
        code, result = self.publish(relative)
        self.assertEqual(code, 0, result)

    def test_active_binding_still_refuses_from_linked_checkout(self):
        self.retirement_path.unlink()
        result = self.assert_refused()
        self.assertEqual(result["code"], "SPEC_CONFLICT")

    def test_retired_worker_still_refuses_from_both_checkouts(self):
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "retired-worker"}):
            for project in (self.project, self.linked):
                with self.subTest(project=project.name):
                    result = self.assert_refused(project)
                    self.assertIn("retained workers", result["error"])

    def test_same_repository_different_project_scope_refuses(self):
        sibling = self.linked / "sibling"
        shutil.copytree(self.project / "docs", sibling / "docs")
        self.write_records(sibling)
        result = self.assert_refused(sibling)
        self.assertEqual(result["code"], "SPEC_CONFLICT")

    def test_foreign_repository_cannot_borrow_retirement(self):
        foreign = self.root / "foreign"
        fixtures.git(self.project, "clone", "--quiet", "--no-local", str(self.project), str(foreign))
        shutil.copytree(self.project / "docs", foreign / "docs")
        # Even a copied receipt claiming the destination's common directory
        # cannot turn the recorded source project into the destination's scope.
        binding, _ = ownership.paths(foreign)
        self.record["git_common_dir"] = str(binding.parent.parent)
        self.write_records(foreign)
        result = self.assert_refused(foreign)
        self.assertEqual(result["code"], "SPEC_CONFLICT")

    def test_unregistered_git_pointer_alias_refuses(self):
        alias = self.root / "alias"
        alias.mkdir()
        shutil.copy2(self.linked / ".git", alias / ".git")
        shutil.copytree(self.project / "docs", alias / "docs")
        result = self.assert_refused(alias)
        self.assertEqual(result["code"], "SPEC_CONFLICT")

    def test_changed_binding_and_migration_digest_still_refuse(self):
        self.record["binding_sha256"] = "0" * 64
        self.write_records(self.project)
        self.assert_refused()
        self.record["binding_sha256"] = contracts.digest(self.binding_bytes)
        self.record["migration_receipt_sha256"] = "invalid"
        self.write_records(self.project)
        self.assert_refused()

    def test_stale_head_and_documents_still_refuse(self):
        self.assert_refused(expected_git_head="0" * 40)
        self.assert_refused(expected_design_sha256="0" * 64)

    def test_ownership_change_during_publication_rolls_back(self):
        replace = transaction._replace_at

        def change_retirement(directory, name, value, expected):
            replace(directory, name, value, expected)
            self.record["migration_journal_sha256"] = "c" * 64
            self.write_records(self.project)

        with mock.patch.object(transaction, "_replace_at", side_effect=change_retirement):
            with self.assertRaises(contracts.ProjectSpecError):
                transaction.publish_spec_pair(
                    self.linked,
                    requirements_candidate=self.fixture.candidate_requirements,
                    design_candidate=self.fixture.candidate_design,
                    expected_git_head=contracts._run_git(self.linked, "rev-parse", "HEAD"),
                    expected_requirements_sha256=contracts.digest(self.fixture.old_requirements),
                    expected_design_sha256=contracts.digest(self.fixture.old_design),
                    operation_id="retired-cas-conflict",
                )
        self.assert_originals(self.linked)


if __name__ == "__main__":
    unittest.main()
