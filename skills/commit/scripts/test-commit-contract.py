#!/usr/bin/env python3
"""Static contract checks for local and worktree-delegated commits."""

from __future__ import annotations

from pathlib import Path
import unittest


SKILLS_ROOT = Path(__file__).resolve().parents[2]


class CommitContractTest(unittest.TestCase):
    def text(self, relative: str) -> str:
        return (SKILLS_ROOT / relative).read_text(encoding="utf-8")

    def test_commit_keeps_whole_repo_local_only_safety(self) -> None:
        skill = self.text("commit/SKILL.md")
        for required in (
            "git add -A",
            "normal hooks",
            "Never push",
            "Stop before staging obvious secrets",
            "Never use `--no-verify`",
            "Never use `--allow-empty`",
            "git write-tree",
            "HEAD^{tree}",
            "temporary index",
            "one-shot private claim token",
            "digest-pinned helper",
            "Project lifecycle state is advisory",
            "attestations are not required",
            "REVIEW_REQUIRED",
            "coordinator-owned `task-finish`",
            "Workers do not invoke this root commit transaction",
            "repository-shaping Git environment",
            "Reject obsolete worker commit authorizations",
        ):
            self.assertIn(required, skill)

    def test_direct_transaction_is_explicit_hidden_and_hook_registered(self) -> None:
        skill = self.text("commit/SKILL.md")
        readme = self.text("commit/README.md")
        hook_manifest = self.text("commit/assets/hooks.json.template")
        for required in (
            "Classify the actual root-user request semantically",
            "--intent-sha256",
            "quoted examples",
            "canonical installed `commit_transaction.py prepare`",
            "canonical installed `commit_transaction.py execute`",
            "private `review` transition",
            "original authorized task grant",
        ):
            self.assertIn(required, skill)
        for required in (
            "UserPromptSubmit",
            "commit_intent.py",
            "Recording commit intent context",
        ):
            self.assertIn(required, hook_manifest)
        for required in (
            "`$commit [commit-message]`",
            "run $commit [commit-message]",
            "PREPARED",
            "STALE",
            "REVIEW_REQUIRED",
            "commit_transaction.py",
            "coordinator-owned `task-finish`",
            "Repository-shaping Git environment",
            "reject obsolete",
        ):
            self.assertIn(required, readme)

    def test_implement_preserves_dirty_source_and_coordinator_commit_ownership(self) -> None:
        task_skill = " ".join(self.text("implement/SKILL.md").split())
        for required in (
            "execute committed history and block if the task depends",
            "on uncommitted product/spec content",
            "Never copy source dirt into a worker",
            "Both `implemented` and `verified_no_change` proposals may proceed after native termination.",
            "The former requires one direct-child commit; the latter requires independent task acceptance",
            "through `validate-target --task` at its exact clean base and creates no commit.",
            "`task-result --result <private-json> --termination <observation>`",
            "`task-finish --receipt`",
            "Never project summary, validation or review into a second completion path",
        ):
            self.assertIn(required, task_skill)
        self.assertNotIn("invokes `$commit` exactly once", task_skill)
        loop = " ".join(self.text("implement/references/implementation-loop.md").split())
        self.assertIn("Dirty source content remains untouched.", loop)
        self.assertIn(
            "A source drift blocker retains the exact verified integration for later reconciliation.",
            loop,
        )

    def test_worktree_delegation_is_fresh_bounded_and_exact(self) -> None:
        commit_skill = self.text("commit/SKILL.md")
        worktree_skill = self.text("worktree/SKILL.md")
        for required in (
            "fresh explicit `$worktree integrate <name>`",
            "ordinary child first or its primary source",
            "same branch, exactly one",
            "direct-descendant commit",
            "Never commit a nested/coordinated child",
            "durable source-scoped preparation claim",
        ):
            self.assertIn(required, commit_skill)
        for required in (
            "commit_order",
            "ordinary child first, primary source second",
            "Retain every successful commit",
            "integration-preflight",
            "--expected-source-head",
            "--expected-child-head",
            "integration-commit",
            "--expected-tree",
            "--preparation-token",
        ):
            self.assertIn(required, worktree_skill)

    def test_commit_skills_allow_selection_but_worktree_stays_explicit(self) -> None:
        for name in ("commit", "commit-push"):
            self.assertIn("allow_implicit_invocation: true", self.text(f"{name}/agents/openai.yaml"))
            self.assertNotIn("disable-model-invocation: true", self.text(f"{name}/SKILL.md"))
        self.assertIn("allow_implicit_invocation: false", self.text("worktree/agents/openai.yaml"))

    def test_checkout_completion_has_one_owner_and_preserves_handoffs(self):
        contract = self.text("create-pr/references/checkout-completion.md")
        for required in (
            "checkout-target",
            "complete-checkout",
            "--mode pause",
            "--mode record-merge",
            "--mode finalize",
            "after closure",
            "without integrating",
            "unfinished publication target",
            "schema",
            "already-merged observation",
            "publication",
            "remote-only",
        ):
            self.assertIn(required, contract)
        for skill in ("create-pr", "merge-pr"):
            self.assertIn(
                "checkout-completion",
                self.text(f"{skill}/SKILL.md").replace(
                    "checkout completion", "checkout-completion"
                ),
            )
        review = self.text("review-pr/SKILL.md")
        self.assertIn("private-review", review)
        self.assertIn("caller checkout, index, files and local refs untouched", review)
        private = self.text("create-pr/references/private-review.md")
        for action in ("begin-review", "begin-isolated", "open-review", "review-context", "cleanup-review"):
            self.assertIn(action, private)
        for skill, ref in (
            ("publish-release", "orchestration"),
            ("publish-helm", "ordinary-publication"),
            ("publish-image", "ordinary-publication"),
        ):
            text = self.text(f"{skill}/references/{ref}.md")
            self.assertIn("--checkout-policy preserve", text)
            self.assertIn("no child finalizes", text)
        merge = self.text("merge-pr/references/completion-verification.md")
        self.assertIn("closes", merge)
        self.assertIn("Do not switch branches or", merge)
        self.assertIn("local branch update/skip", merge)

    def test_review_consumes_shared_branch_access_without_extra_authority(self):
        review = self.text("review-pr/SKILL.md")
        self.assertIn("references/branch-access.md", review)
        access = self.text("review-pr/references/branch-access.md")
        for term in ("inspect-pr-access", "maintainer_can_modify", "unknown",
                     "unchanged", "status-label access separately", "GITHUB_TOKEN",
                     "not an authorization receipt", "no Git command"):
            self.assertIn(term, access)
        publication = self.text("create-pr/references/pr-publication.md")
        self.assertIn("inspect-pr-access", publication)
        self.assertIn("fresh checks before publication", publication)


if __name__ == "__main__":
    unittest.main()
