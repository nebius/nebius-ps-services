"""Real source-package scale, bounded records, and exact projection evidence."""

import copy
import json
import unittest
from pathlib import Path
from unittest import mock

import test_workflow_source_revision as fixtures
import workflow_execution as engine
import workflow_revision as revision
import workflow_source_revision as source
from workflow_state import WorkflowError, digest, read, stable, write


class SourceProjectionScaleTests(fixtures.SourceFixture):
    obligation_count = 7000
    coverage_reason = "Required behavior remains bound to its whole source file. " * 6

    def test_full_scale_eligibility_prepare_commit_carry_seal_and_replay(self):
        self.qualify()

    def test_full_scale_reviewed_helper_adoption_keeps_composed_records_bounded(self):
        import workflow_impact as impact
        import workflow_support_revision as support
        old = read(self.run / "bases/SLICE-001" / (self.basis + ".json"))
        identities = copy.deepcopy(old["identities"])
        changed = str(Path(source.__file__).resolve())
        identities[changed] = "f" * 64
        coordinator = engine._load_coordinator(self.run, "SLICE-001")
        path = self.run / "context/source-helper-review.json"
        write(path, {"schema": support.REVIEW, "old_basis_sha256": self.basis,
                     "old_assignment_digest": self.assignment["assignment_digest"],
                     "worker_result_receipt_sha256": self.blocked["receipt_sha256"],
                     "candidate_sha256": digest(support._candidate(coordinator, self.assignment)),
                     "files": {changed: {"before": old["identities"][changed], "after": "f" * 64}},
                     "code_review": "passed", "security_review": "passed",
                     "checks": [{"command": "Synthetic frozen helper delta", "outcome": "passed"}]})
        with mock.patch.object(impact, "_identity_files", return_value=identities):
            self.qualify(helper_review=path)

    def qualify(self, *, helper_review=None):
        from workflow_program import verify_inputs
        full = verify_inputs(self.run, self.integration)["bundle"]
        self.assertGreater(len(stable(full)), 4 * 1024 * 1024)
        control_path = self.repair._control_path(self.run, "SLICE-001")
        control = read(control_path)
        proof = source.source_revision_eligibility(self.run, "SLICE-001", self.assignment,
            self.blocked["receipt_sha256"], self.declaration_path, self.session, helper_review=helper_review)
        self.assertLess(len(stable(proof)), 4 * 1024 * 1024)
        sizes = {"full_bundle": len(stable(full)), "eligibility": len(stable(proof))}
        projected = proof["source"]["bundle"]
        self.assertEqual(projected["schema"], source.BUNDLE_PROJECTION)
        self.assertEqual(projected["obligation_basis"], full["obligation_basis"])
        self.assertEqual(projected["obligation_count"], 7000)
        self.assertEqual(projected["validated_bundle_sha256"], digest(full))
        for key in ("coverage", "planning", "paths"):
            self.assertNotIn(key, projected)
            self.assertEqual(projected["collections"][key]["sha256"], digest(full[key]))
        def prepare():
            return revision.prepare_source_revision(self.run, "SLICE-001", self.classification["classification_id"],
                self.dispatch["dispatch_id"], [self.termination], self.declaration_path, self.session,
                helper_review=helper_review)
        prepared = prepare()
        self.assertEqual(prepare(), prepared)
        self.author(prepared)
        sealed = self.seal()
        self.assertEqual(self.seal(), sealed)
        self.assertEqual(len(sealed["replacement"]["affected_obligations"]), 7000)
        self.assertEqual(set(projected["obligation_basis"]),
                         set(sealed["replacement"]["bundle"]["obligation_basis"]))
        self.assertEqual(read(control_path), control)
        directory = revision._directory(self.run, "SLICE-001", self.dispatch["dispatch_id"], "source")
        for name in ("prepare.json", "commit.json", "carry.json", "sealed.json"):
            path = directory / name
            value = read(path)
            self.assertEqual(path.read_bytes(), stable(value))
            self.assertLessEqual(path.stat().st_size, 4 * 1024 * 1024)
            sizes[name] = path.stat().st_size
        print("SOURCE_PROJECTION_SCALE " + json.dumps({"obligations": 7000, "helper_adoption": helper_review is not None,
                                                       "bytes": sizes}, sort_keys=True))


class SourceProjectionTamperTests(fixtures.SourceFixture):
    def test_projected_obligation_and_digest_tamper_deny_replay_before_semantic_effects(self):
        prepared = self.prepare()
        self.author(prepared)
        sealed = self.seal()
        directory = revision._directory(self.run, "SLICE-001", self.dispatch["dispatch_id"], "source")
        objective_path = self.run / "objective.json"
        control_path = self.repair._control_path(self.run, "SLICE-001")
        objective, control = objective_path.read_bytes(), control_path.read_bytes()
        for name in ("prepare.json", "commit.json"):
            with self.subTest(record=name):
                path = directory / name
                original = path.read_bytes()
                value = read(path)
                if name == "prepare.json":
                    value["source"]["source"]["bundle"]["obligation_basis"].pop("AC-001")
                else:
                    value["replacement"]["bundle"]["validated_bundle_sha256"] = "f" * 64
                # Even recomputing this one record cannot alter its admitted crosslinks.
                value["sha256"] = digest({k: v for k, v in value.items() if k != "sha256"})
                try:
                    write(path, value)
                    with self.assertRaises((engine.ExecutionError, WorkflowError)):
                        self.seal()
                    self.assertEqual(engine.head(self.integration), sealed["head"])
                    self.assertEqual(objective_path.read_bytes(), objective)
                    self.assertEqual(control_path.read_bytes(), control)
                finally:
                    path.write_bytes(original)
                self.assertEqual(self.seal(), sealed)


if __name__ == "__main__":
    unittest.main()
