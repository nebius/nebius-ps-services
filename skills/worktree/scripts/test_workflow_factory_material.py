"""Real Git and paired-owner tests for pre-execution material steering."""
import copy
import hashlib
import json
from pathlib import Path
import unittest
from unittest import mock

import workflow_factory as factory
import workflow_factory_material as material
import workflow_execution as engine
from workflow_state import digest, read, write
from test_workflow_execution import git
import test_workflow_spec_bootstrap as bootstrap


class MaterialPublicationTests(unittest.TestCase):
    def setUp(self):
        self.f = f = bootstrap.SdlcContractPreparationTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.managed_project()
        body = b'[{"id":"AC-001","status":"unspecified"}]\n'
        phases = [{"id": "P1", "depends_on": [], "exit_criteria": ["AC-001"]}]
        self.manifest = {"schema": "maintain-project-specs/source-bundle-v2", "conflicts": [],
            "planning": {"mode": "derived", "sources": ["docs/contracts/contract.json"],
                         "rationale": "One contract needs one milestone", "phases": phases},
            "sources": [{"path": "docs/contracts/contract.json", "sha256": hashlib.sha256(body).hexdigest(),
                         "authority": "normative", "role": "contract", "ids": ["AC-001"],
                         "references": [], "id_field": "id"}],
            "coverage": [{"source_id": "AC-001", "kind": "acceptance", "disposition": "required",
                          "requirements": ["REQ-001"], "features": ["FEAT-001"], "reason": "Required behavior"}]}
        f.program = {"schema": "workflow/program-v2", "uat_criteria": [], "phases": phases,
                     "slices": [{"id": "SLICE-001", "phase": "P1", "depends_on": [],
                                 "feature_ids": ["FEAT-001"], "requirement_ids": ["REQ-001"],
                                 "criteria": ["AC-001"], "regression_criteria": [], "change_kind": "non-runtime",
                                 "implementation_coverage": {"AC-001": ["fixture-readme"]}}]}
        raw = json.dumps(self.manifest).encode()
        f.objective["inputs"] = {"manifest": "docs/contracts/manifest.json", "manifest_sha256": hashlib.sha256(raw).hexdigest(),
                                 "program_sha256": digest(f.program)}
        f.bundle_files = {"docs/contracts/manifest.json": raw, "docs/contracts/contract.json": body}
        f.publish_and_plan()
        self.run, self.project, self.repo, self.session = f.run_dir, f.project, f.repo, f.session
        state = read(self.run / "run.json")
        write(self.run / "current-state.json", {"state_version": 2, "run_id": self.run.name,
              "project_id": state["project_id"], "current_execution": None, "checkpoint_id": "checkpoint-0001",
              "current_phase": "sdlc-auto-steering", "status": "running", "needs_human": False})
        import workflow_capacity
        factory.activate(self.run, expected_policy=workflow_capacity.digest(workflow_capacity.policy(self.run)), session=self.session)
        f.plan.write_text(f.plan.read_text().replace("# FEAT-001", "# SLICE-001")
                         .replace("- Requirements: REQ-001", "- Requirements: REQ-001\n- Features: FEAT-001"))
        from test_workflow_fixture import prepare_execution
        prepare_execution(self.run, self.project, "SLICE-001", f.plan, None, session=self.session)
        # The publication has no selected execution of its own. An existing
        # prepared peer and its drafts/basis remain owned by the normal planner.
        self.peer = engine.coordinator_path(self.run, "SLICE-001").read_bytes()
        latest = read(self.run / "objective.json")["revisions"][-1]
        accepted = read(self.run / latest["snapshot"])
        after = copy.deepcopy(accepted)
        changed = body.replace(b'"unspecified"', b'"409"')
        manifest = copy.deepcopy(self.manifest)
        manifest["sources"][0]["sha256"] = hashlib.sha256(changed).hexdigest()
        manifest["planning"]["rationale"] += "; qualify the clarified status in the same milestone"
        manifest_raw = json.dumps(manifest).encode()
        after["inputs"].update(manifest="docs/contracts/manifest.v2.json", manifest_sha256=hashlib.sha256(manifest_raw).hexdigest())
        after["clarifications"].append("Correct the missing status and freshly qualify the current contract.")
        after["provenance"] = {"kind": "steering", "source_sha256": "b" * 64}
        self.proposal = {"schema": "workflow/factory-material-proposal-v1", "objective_before": latest["sha256"],
                         "objective_after": after, "aggregate_head": engine.head(self.repo), "files": {},
                         "message": "fix: clarify material source status"}
        for name, raw in {"docs/contracts/contract.json": changed, "docs/contracts/manifest.v2.json": manifest_raw,
                          **{f"docs/{n}.md": (self.project / f"docs/{n}.md").read_bytes()
                             for n in ("requirements", "design")}}.items():
            path = "context/material/" + name
            target = self.run / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
            target.chmod(0o600)
            self.proposal["files"][name] = {"before": material._file(self.project, name),
                "after": {"mode": 0o644, "artifact": {"path": path, "sha256": hashlib.sha256(raw).hexdigest()}}}
        self.epoch = digest(factory.epoch(self.run))
        self.queue()

    def queue(self):
        review = {"schema": "workflow/factory-material-review-v1",
                  "proposal_sha256": digest({k: v for k, v in self.proposal.items() if k != "review"}),
                  "disposition": "approved", "historical_evidence": "retain", "current_evidence": "fresh-qualification-required"}
        path = self.run / "context/material-review.json"
        write(path, review)
        self.proposal["review"] = {"path": str(path.relative_to(self.run)), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        write(self.run / "context/material-proposal.json", self.proposal)
        factory.queue_change(self.run, {"reference": "context/material-proposal.json", "sha256": digest(self.proposal),
                             "reason": "Apply the accepted material design correction"}, expected_epoch=self.epoch, session=self.session)

    def publish(self):
        return material.publish(self.run, self.proposal, expected_epoch=self.epoch, session=self.session)

    def test_publication_preserves_peer_and_keeps_replan_fence(self):
        old = (self.project / "docs/contracts/manifest.json").read_bytes()
        result = self.publish()
        self.assertEqual(result["status"], "PUBLISHED_REPLAN_REQUIRED")
        self.assertEqual(self.publish(), result)
        self.assertEqual(engine.coordinator_path(self.run, "SLICE-001").read_bytes(), self.peer)
        self.assertEqual((self.project / "docs/contracts/manifest.json").read_bytes(), old)
        self.assertIsNotNone(factory.pending(self.run))
        self.assertEqual(digest(factory.epoch(self.run)), self.epoch)
        self.assertEqual(read(self.run / "objective.json")["revisions"][-1]["sha256"], self.proposal["objective_before"])
        import workflow_interop
        self.assertEqual(workflow_interop.load(self.run)["promoted_head"], result["head"])

    def test_partial_source_and_commit_publication_resume_exactly(self):
        import workflow_author_operations
        original = workflow_author_operations._publish_data
        def cut(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError("source cut")
        with mock.patch.object(workflow_author_operations, "_publish_data", side_effect=cut):
            with self.assertRaisesRegex(RuntimeError, "source cut"):
                self.publish()
        import workflow_interop
        with mock.patch.object(workflow_interop, "record_promotion", side_effect=RuntimeError("promotion cut")):
            with self.assertRaisesRegex(RuntimeError, "promotion cut"):
                self.publish()
        committed = engine.head(self.repo)
        result = self.publish()
        self.assertEqual(result["head"], committed)
        self.assertEqual(git(self.repo, "rev-list", "--count", self.proposal["aggregate_head"] + "..HEAD"), "1")

    def test_unrelated_dirty_and_live_validation_deny_before_effects(self):
        (self.repo / "unrelated.txt").write_text("preserve\n")
        with self.assertRaisesRegex(engine.ExecutionError, "clean aggregate"):
            self.publish()
        (self.repo / "unrelated.txt").unlink()
        operation = self.run / "execution/SLICE-001/validation/operations/live.json"
        write(operation, {"schema": "workflow/validation-operation-v2", "status": "running"})
        with self.assertRaisesRegex(Exception, "not quiescent"):
            self.publish()
        self.assertEqual(engine.head(self.repo), self.proposal["aggregate_head"])

    def snapshot(self):
        paths = [self.project / name for name in self.proposal["files"]]
        paths += list((self.f.home / "project-specs").rglob("*.json"))
        paths += list((self.run / "factory/material").rglob("*.json"))
        index = Path(git(self.repo, "rev-parse", "--path-format=absolute", "--git-path", "index"))
        paths.append(index)
        return {str(path): path.read_bytes() if path.exists() else None for path in paths}

    def test_lease_and_hidden_index_refuse_before_any_publication(self):
        from workflow_state import WorkflowError
        for flag in ("assume-unchanged", "skip-worktree"):
            git(self.repo, "update-index", "--" + flag, "README.md")
            before = self.snapshot()
            with self.assertRaisesRegex(engine.ExecutionError, "index flags"):
                self.publish()
            self.assertEqual(self.snapshot(), before)
            git(self.repo, "update-index", "--no-" + flag, "README.md")
        before = self.snapshot()
        with mock.patch("workflow_interop.validate_contract_lease", side_effect=WorkflowError("OWNERSHIP_INVALID", "lease released")):
            with self.assertRaisesRegex(WorkflowError, "lease released"):
                self.publish()
        self.assertEqual(self.snapshot(), before)

    def test_pair_and_precommit_journal_cuts_keep_one_commit(self):
        from project_specs_lib import transaction
        original = transaction.publish_spec_pair
        def pair_cut(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError("pair cut")
        with mock.patch.object(transaction, "publish_spec_pair", side_effect=pair_cut):
            with self.assertRaisesRegex(RuntimeError, "pair cut"):
                self.publish()
        immutable = factory.immutable
        def journal_cut(path, value):
            immutable(path, value)
            if path.name == "commit.json":
                raise RuntimeError("journal cut")
        with mock.patch.object(factory, "immutable", side_effect=journal_cut):
            with self.assertRaisesRegex(RuntimeError, "journal cut"):
                self.publish()
        result = self.publish()
        self.assertEqual(engine.head(self.repo), result["head"])
        self.assertEqual(git(self.repo, "rev-list", "--count", self.proposal["aggregate_head"] + "..HEAD"), "1")
        self.assertEqual(engine.coordinator_path(self.run, "SLICE-001").read_bytes(), self.peer)
        self.assertIsNotNone(factory.pending(self.run))

    def test_review_scope_and_identity_fail_closed(self):
        with self.assertRaises(Exception):
            material.publish(self.run, self.proposal, expected_epoch=self.epoch, session="other-coordinator")
        accepted = read(self.run / read(self.run / "objective.json")["revisions"][-1]["snapshot"])
        changed = copy.deepcopy(self.proposal)
        changed["objective_after"]["completion"]["live_operations"].append("unrelated-operation")
        with self.assertRaisesRegex(engine.ExecutionError, "preserve objective"):
            material._candidate(self.run, self.project, changed, accepted)
        changed = copy.deepcopy(self.proposal)
        changed["message"] = "unreviewed message"
        with self.assertRaisesRegex(engine.ExecutionError, "review does not bind"):
            material._candidate(self.run, self.project, changed, accepted)
        self.assertEqual(engine.head(self.repo), self.proposal["aggregate_head"])


if __name__ == "__main__":
    unittest.main()
