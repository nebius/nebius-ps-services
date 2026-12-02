"""Real Git/driver effects; native, delivery and repair peers are explicit fixtures."""

import base64
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import workflow_completed_test_revision as owner
import workflow_composition as composition
import workflow_execution as engine
import workflow_validation as validation
from workflow_state import WorkflowError, atomic_bytes, digest, read, write
import test_workflow_completed_test_revision as fixture

git = fixture.git


class CompletedPinTests(unittest.TestCase):
    def setUp(self):
        f = self.f = fixture.CompletedTestRevisionTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.run, self.repo, self.execution = f.run, f.repo, f.execution
        self.driver, self.incoming = "tests/driver.py", "tests/incoming.py"
        original = "GENERATOR = False\n" + "# stable assertion context\n" * 20 + "UNIX = False\nassert GENERATOR and UNIX\n"
        self.original_bytes = original.encode()
        before = {"mode": "100644", "sha256": engine.sha256_bytes(self.original_bytes)}
        (self.repo / self.driver).write_text(original)
        self.stable_input = "tests/stable.py"
        stable_raw = b"# independently pinned unaffected input\n"
        (self.repo / self.stable_input).write_bytes(stable_raw)
        (self.repo / self.incoming).write_text(
            "from pathlib import Path\nimport hashlib\nimport runpy\n"
            + "FROZEN_INPUTS = {\n    'tests/driver.py': '" + before["sha256"] + "',\n"
            + "    'tests/stable.py': '" + engine.sha256_bytes(stable_raw) + "',\n}\n"
            + "for name, expected in FROZEN_INPUTS.items():\n"
            + "    actual = hashlib.sha256(Path(name).read_bytes()).hexdigest()\n"
            + "    if actual != expected: print('frozen-input-drift', name, expected, actual)\n"
            + "    assert actual == expected, 'frozen-input-drift'\n"
            + "runpy.run_path('tests/driver.py')\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "original qualified drivers")
        seed = git(self.repo, "rev-parse", "HEAD")
        f.head, f.before = seed, before
        f.original.update(integration_head=seed, base_branch="aggregate")
        f.completion["result_sha"] = seed
        write(f.completion_path, f.completion)
        pin_check = {"id": "pin-driver", "argv": ["{python}", "-B", self.incoming],
                     "execution_policy": {"observation_interval_seconds": 30, "deadline": None}, "environment_keys": []}
        earlier_check = {**pin_check, "id": "earlier-check", "environment_keys": ["LANG"],
                         "argv": ["{python}", "-B", "-c", "import os; assert os.environ.get('LANG') != 'fixture_failure', 'earlier-failure'"]}
        f.validation = {"schema": validation.SCHEMA, "task_checks": {"TASK-001": [pin_check]},
                        "wave_checks": [pin_check], "final_checks": [earlier_check, pin_check]}
        f.basis_value = {**f.basis_value, "validation_plan_sha256": validation.digest(f.validation),
                         "identities": {**f.basis_value["identities"], str(Path(validation.__file__).resolve()):
                                        engine.sha256_bytes(Path(validation.__file__).read_bytes())}}
        f.basis = engine.canonical_digest(f.basis_value)
        write(self.run / "bases" / self.execution / (f.basis + ".json"), f.basis_value)
        write(self.run / "execution" / self.execution / "validation/plans" / (validation.digest(f.validation) + ".json"), f.validation)
        f.authority["fingerprints"]["basis"] = "sha256:" + f.basis
        f.checks[-1].update(basis_sha256=f.basis, check=pin_check)
        f.checks.append({**f.checks[-1], "check": earlier_check})
        f.intent.update(candidate_head=seed, incorporated={"SLICE-001": digest(f.completion)}, checks=copy.deepcopy(f.checks))
        f.reference = digest(f.intent)
        write(self.run / "factory/compositions" / f.reference / "intent.json", f.intent)
        f.retired["failure"]["candidate_head"] = seed
        f.authority["integration_commit"] = seed
        f.declaration["composition_reference"] = f.reference
        f.declaration["files"][self.driver].update(completion_sha256=digest(f.completion), before=before)
        write(f.declaration_path, f.declaration)

        self.outer = f.root / "outer"
        git(self.repo, "worktree", "add", "-q", "-b", "aggregate", str(self.outer), seed)
        f.original["project_root"] = str(self.outer)
        write(engine.coordinator_path(self.run, self.execution), f.original)
        correction_raw = original.replace("UNIX = False", "UNIX = True").encode()
        (self.outer / self.driver).write_bytes(correction_raw)
        git(self.outer, "commit", "-qam", "test: allow runtime fixture sockets")
        self.aggregate = git(self.outer, "rev-parse", "HEAD")
        self.correction_id, correction_owner = "3" * 64, "SLICE-003"
        self.correction_authority = {"classification_id": "4" * 64, "dispatch_id": self.correction_id,
                                     "failure_sha256": "5" * 64, "integration_commit": seed}
        correction_prepare = owner._save(owner._directory(self.run, correction_owner, self.correction_id) / "prepare.json", {
            "schema": owner.PREFIX + "prepare-v1", "execution_id": correction_owner, "revision_id": self.correction_id,
            "parent": seed, "test_files": {self.driver: before}, "authority": self.correction_authority,
            "original_checks": copy.deepcopy(f.checks), "declaration": {"files": copy.deepcopy(f.declaration["files"])}})
        after = {self.driver: {"mode": "100644", "sha256": engine.sha256_bytes(correction_raw)}}
        review = self.review(correction_prepare, after)
        binding = {"schema": owner.PREFIX + "commit-v1", "execution_id": correction_owner, "revision_id": self.correction_id,
            "prepare_sha256": correction_prepare["sha256"], "parent": seed, "review_sha256": digest(review),
            "message": "test: allow runtime fixture sockets", "tree": git(self.outer, "rev-parse", "HEAD^{tree}")}
        directory = owner._directory(self.run, correction_owner, self.correction_id)
        owner._save(directory / "commit.json", binding)
        correction_seal = owner._save(directory / "sealed.json", {**binding, "schema": owner.PREFIX + "sealed-v1",
            "head": self.aggregate, "after": after, "review": review})
        correction_completion = {"execution_id": correction_owner, "result_sha": self.aggregate}
        write(self.run / "delivery" / correction_owner / "completion.json", correction_completion)
        repair_completion = {"schema": "agentic-sdlc/repair-completion-v1", "execution_id": correction_owner,
                             "dispatch_id": self.correction_id, "result": "succeeded"}
        write(self.run / "repairs" / correction_owner / "completions" / (self.correction_id + ".json"),
              {**repair_completion, "sha256": digest(repair_completion)})

        prior_prepare = f.prepare()
        candidate_raw = original.replace("GENERATOR = False", "GENERATOR = True").encode()
        (self.repo / self.driver).write_bytes(candidate_raw)
        write(f.review_path, self.review(prior_prepare, {self.driver: {"mode": "100644", "sha256": engine.sha256_bytes(candidate_raw)}}))
        prior_seal = f.seal()
        self.prior = prior_prepare, prior_seal
        coordinator = f.coordinator()
        coordinator.pop("factory_replan_from")
        coordinator["plan_digest"] = engine.sha256_bytes(b"distinct complete plan\n")
        f.basis_value = {**f.basis_value, "plan_digest": coordinator["plan_digest"]}
        f.basis = engine.canonical_digest(f.basis_value)
        write(self.run / "bases" / self.execution / (f.basis + ".json"), f.basis_value)
        write(engine.coordinator_path(self.run, self.execution), coordinator)
        self.head = prior_seal["head"]
        self.dispatch, self.classification = "6" * 64, "7" * 64
        self.checks = copy.deepcopy(f.checks)
        for row in self.checks:
            if row["execution_id"] == self.execution:
                row.update(basis_sha256=f.basis, plan_sha256=coordinator["plan_digest"])
        self.checks.append({"execution_id": correction_owner, "basis_sha256": "8" * 64, "plan_sha256": "9" * 64,
                           "check": {"id": "correction", "argv": ["true"]}})
        self.failure, failure_path = self.receipt()
        self.assertEqual(self.failure["outcomes"][-1]["outcome"], "failed")
        self.cause = {"observed_at": "2026-11-29T00:00:00Z", "head": self.head,
            "driver_sha256": engine.sha256_bytes((self.repo / self.incoming).read_bytes()), "frozen_input_count": 2,
            "mismatches": [{"path": self.driver, "expected": before["sha256"], "actual": engine.sha256_bytes(candidate_raw)}],
            "diagnostic_source": "private-fixture", "console_reconstruction": {
                "bytes": self.failure["outcomes"][-1]["output_bytes"][0], "sha256": self.failure["outcomes"][-1]["output_sha256"][0],
                "serializer_source": "exact fixture print", "raw_stdout_recovered": True},
            "earliest_failure": "frozen-inputs/frozen-input-drift", "snapshot_created": False,
            "substantive_checks_run": False, "causal_owner": "incoming literal pin", "repair_status": "not_attempted"}
        self.cause_reference = {"path": "evidence/pin-cause.json", "sha256": digest(self.cause)}
        # Original diagnostic files need not use the workflow semantic serializer.
        # Keep a real private byte preimage distinct from its semantic identity.
        atomic_bytes(self.run / self.cause_reference["path"],
                     (json.dumps(self.cause, indent=2) + "\n").encode(), exclusive=True)
        self.cause_event_sha = engine.sha256_bytes((self.run / self.cause_reference["path"]).read_bytes())
        self.authority = {**f.authority, "classification_id": self.classification, "dispatch_id": self.dispatch,
            "event_id": "e" * 64, "integration_commit": self.head, "failure_sha256": digest(self.failure),
            "fingerprints": {**f.authority["fingerprints"], "basis": "sha256:" + f.basis,
                             "plan": "sha256:" + coordinator["plan_digest"]},
            "parent": {"suspension_id": "a" * 64, "dispatch_id": "b" * 64, "context_sha256": "c" * 64}}
        self.peer = SimpleNamespace(
            completed_test_authority=lambda *_, **__: copy.deepcopy(self.correction_authority),
            completed_test_pin_authority=lambda *_, **__: copy.deepcopy(self.authority),
            _load_event=lambda *_: {"evidence_digests": {"causal_binding": "sha256:" + self.cause_event_sha}},
            _repair_root=lambda run, execution: run / "repairs" / execution, _read_json=read, _digest=digest)
        for patch in [mock.patch("workflow_task_acceptance._repair_owner", return_value=self.peer),
                      mock.patch("workflow_composition._checks", side_effect=lambda *_, **__: copy.deepcopy(self.checks)),
                      mock.patch("workflow_composition._historical_checks", side_effect=lambda *_: copy.deepcopy(f.intent["checks"]))]:
            patch.start()
            self.addCleanup(patch.stop)
        before_incoming = owner._pin_identity(owner._pin_blob(self.repo, self.head, self.incoming)[0])
        self.declaration = {"schema": owner.PIN_PREFIX + "declaration-v1", "failure": {"path": failure_path, "sha256": digest(self.failure)},
            "prior_seal": {"revision_id": prior_seal["revision_id"], "sha256": prior_seal["sha256"]},
            "aggregate_head": self.aggregate, "incoming_drivers": {self.incoming: {"check_sha256": digest(self.checks[1]), "before": before_incoming}},
            "dependencies": {self.driver: {"prior_seal": {"revision_id": prior_seal["revision_id"], "sha256": prior_seal["sha256"]},
                "candidate_before": prior_seal["after"][self.driver], "check_owner": {"execution_id": "SLICE-001",
                    "completion_sha256": digest(f.completion), "qualified_check_sha256": digest(self.checks[0])},
                "correction_owner": {"execution_id": correction_owner, "completion_sha256": digest(correction_completion),
                    "result_sha": self.aggregate, "correction_seal": {"revision_id": self.correction_id, "sha256": correction_seal["sha256"]},
                    "after": after[self.driver]}}},
            "pins": [{"incoming_driver": self.incoming, "encoding": "python-literal-frozen-inputs-v1", "key": self.driver, "dependency_path": self.driver}],
            "causal_evidence": self.cause_reference, "helper_reviews": [], "reason": "Preserve both fixture corrections and exact pin closure."}
        self.path = self.run / "evidence/pins.json"
        write(self.path, self.declaration)

    def receipt(self, *, env=None):
        """Run the unchanged checks and publish synthetic producer records for the real historical reader."""
        outcomes = []
        for check in self.f.validation["final_checks"]:
            argv = [sys.executable if part == "{python}" else part for part in check["argv"]]
            result = subprocess.run(argv, cwd=self.repo, env=env, capture_output=True)
            outcomes.append({"id": check["id"], "check_sha256": validation.digest(check), "exit_code": result.returncode,
                "outcome": "failed" if result.returncode else "passed", "local_group_quiescent": True, "output_complete": True,
                "environment_sha256": engine.sha256_bytes(json.dumps({key: (env or os.environ).get(key) for key in check["environment_keys"]}, sort_keys=True).encode()),
                "executable_sha256": engine.sha256_bytes(Path(sys.executable).read_bytes()),
                "output_sha256": [engine.sha256_bytes(result.stdout), engine.sha256_bytes(result.stderr)],
                "output_bytes": [len(result.stdout), len(result.stderr)]})
            if result.returncode:
                break
        receipt = {"schema": validation.RECEIPT, "target": {"run_id": self.run.name, "execution_id": self.execution,
            "wave_id": None, "task_id": None, "basis_sha256": self.f.basis, "head": git(self.repo, "rev-parse", "HEAD"),
            "tree": git(self.repo, "rev-parse", "HEAD^{tree}"), "inputs": {"waves": {"WAVE-001": digest(read(self.f.wave_path))},
                "authoring_checkpoints": []}}, "plan_sha256": validation.digest(self.f.validation),
            "producer_sha256": self.f.basis_value["identities"][str(Path(validation.__file__).resolve())], "outcomes": outcomes}
        sha = validation.digest(receipt)
        root = self.run / "execution" / self.execution / "validation"
        write(root / "receipts" / (sha + ".json"), receipt)
        write(root / "produced" / (sha + ".json"), {"receipt_sha256": sha, "target_sha256": validation.digest(receipt["target"])})
        return receipt, str((root / "receipts" / (sha + ".json")).relative_to(self.run))

    def review(self, prepared, after):
        value = {"schema": (owner.PIN_PREFIX if owner._is_pin(prepared) else owner.PREFIX) + "review-v1",
            "prepare_sha256": prepared["sha256"], "files": {name: {"before": row, "after": after[name]} for name, row in prepared["test_files"].items()},
            "original_checks_sha256": digest(prepared["original_checks"]), "controls": [self.f.evidence], "reason": "Original assertions and both corrections retained."}
        value.update({key: True for key in ("test_only", "criteria_unchanged", "assertions_preserved", "negative_controls_preserved", "full_original_aggregate_required")})
        if owner._is_pin(prepared):
            value.update(all_authorized_dependency_corrections_preserved=True, projection_sha256=digest(prepared["projection"]))
        return value

    def prepare(self):
        return owner.prepare_completed_test_pin_revision(self.run, self.execution, self.classification, self.dispatch, self.path, "fixture")

    def edit(self, prepared):
        for name, encoded in prepared["payloads"].items():
            (self.repo / name).write_bytes(base64.b64decode(encoded))
        write(self.f.review_path, self.review(prepared, prepared["expected_files"]))

    def seal(self):
        return owner.seal_completed_test_revision(self.run, self.execution, self.dispatch, self.f.review_path, "test: reconcile literal pin", "fixture")

    def test_historical_prefix_survives_later_seal_without_qualifying_it(self):
        historical = self.f.coordinator()
        prepared = self.prepare()
        self.edit(prepared)
        self.seal()
        current = self.f.coordinator()
        history = current[owner.HISTORY]
        self.assertEqual(len(history), 2)
        paths = [engine.coordinator_path(self.run, self.execution),
                 *owner._directory(self.run, self.execution, self.dispatch).glob("*.json")]
        before = {path: path.read_bytes() for path in paths}
        with mock.patch.object(owner, "_verify_archive", wraps=owner._verify_archive) as archive:
            self.assertEqual(owner._completed(self.run, self.execution, historical, historical=True), [self.prior])
            self.assertEqual([call.args[2]["revision_id"] for call in archive.call_args_list],
                             [self.prior[0]["revision_id"]])
        self.assertEqual(before, {path: path.read_bytes() for path in paths})
        # Current continuation still refuses the very same truncated list.
        with self.assertRaisesRegex(WorkflowError, "omits or invents"):
            owner._completed(self.run, self.execution, historical)
        for rows in ([], history[1:], list(reversed(history)), history[:1] * 2,
                     [{**history[0], "sha256": "0" * 64}]):
            with self.subTest(rows=rows), self.assertRaises(WorkflowError):
                owner._completed(self.run, self.execution, {**historical, owner.HISTORY: rows}, historical=True)
        # A pending later seal cannot prevent recovery of earlier authority.
        pending = {**current, owner.HISTORY: history[:1], owner.MARKER: self.dispatch,
                   "status": "test_revision_pending"}
        write(engine.coordinator_path(self.run, self.execution), pending)
        self.assertEqual(owner._completed(self.run, self.execution, historical, historical=True), [self.prior])
        write(engine.coordinator_path(self.run, self.execution), current)
        directory = owner._directory(self.run, self.execution, self.prior[0]["revision_id"])
        seal_path = directory / "sealed.json"
        sealed = read(seal_path)
        write(seal_path, {**sealed, "head": "0" * 40})
        with self.assertRaisesRegex(WorkflowError, "receipt changed"):
            owner._completed(self.run, self.execution, historical, historical=True)

    def test_real_union_exact_final_and_projected_driver_drift_control(self):
        self.assertFalse(owner.completed_test_pin_completion_selected(self.run, self.execution,
            self.prior[0]["revision_id"], self.prior[0]["authority"]["classification_id"]))
        prepared = self.prepare()
        self.assertEqual(self.prepare(), prepared)
        self.assertEqual(owner.observe_completed_test_revision(self.run, self.execution), prepared)
        self.edit(prepared)
        sealed = self.seal()
        subprocess.run([sys.executable, "-B", self.incoming], cwd=self.repo, check=True, capture_output=True)
        union = (self.repo / self.driver).read_text()
        self.assertIn("GENERATOR = True", union)
        self.assertIn("UNIX = True", union)
        projection = composition.derive_merge(self.outer, self.aggregate, sealed["head"])
        self.assertEqual(projection["tree"], sealed["projection_after"]["tree"])
        owner.require_pin_projection(self.run, self.execution, self.f.coordinator(), self.aggregate, projection["tree"])
        projected = self.f.root / "projected"
        commit = subprocess.check_output(["git", "commit-tree", projection["tree"], "-p", self.aggregate, "-m", "fixture aggregate"], cwd=self.outer).decode().strip()
        git(self.outer, "worktree", "add", "-q", "--detach", str(projected), commit)
        subprocess.run([sys.executable, "-B", self.incoming], cwd=projected, check=True, capture_output=True)
        (projected / self.driver).write_text(union + "# dependency drift\n")
        failed = subprocess.run([sys.executable, "-B", self.incoming], cwd=projected, capture_output=True)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn(b"frozen-input-drift", failed.stderr)
        self.assertEqual(self.seal(), sealed)

    def test_commit_and_projection_publication_cuts_resume_one_child(self):
        prepared = self.prepare()
        self.edit(prepared)
        save = owner._save
        def cut(path, value):
            if path.name == "result.json":
                raise RuntimeError("projection publication cut")
            return save(path, value)
        with mock.patch.object(owner, "_save", side_effect=cut), self.assertRaisesRegex(RuntimeError, "publication cut"):
            self.seal()
        child = git(self.repo, "rev-parse", "HEAD")
        self.assertNotEqual(child, self.head)
        self.assertEqual(self.seal()["head"], child)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD^"), self.head)

    def test_unselected_prepare_does_not_grant_edit_authority(self):
        with mock.patch.object(engine, "_save_coordinator", side_effect=RuntimeError("selection cut")), self.assertRaises(RuntimeError):
            self.prepare()
        with self.assertRaises(WorkflowError):
            owner.observe_completed_test_revision(self.run, self.execution)
        self.prepare()

    def test_unrelated_source_advance_preserves_closure_changed_dependency_denies(self):
        prepared = self.prepare()
        self.edit(prepared)
        sealed = self.seal()
        (self.outer / "new-delivery.txt").write_text("new independent delivery\n")
        git(self.outer, "add", "-A")
        git(self.outer, "commit", "-qm", "unrelated delivered advance")
        advanced = git(self.outer, "rev-parse", "HEAD")
        projected = composition.derive_merge(self.outer, advanced, sealed["head"])
        owner.require_pin_projection(self.run, self.execution, self.f.coordinator(), advanced, projected["tree"])
        (self.outer / self.driver).write_text((self.outer / self.driver).read_text() + "# later driver correction\n")
        git(self.outer, "commit", "-qam", "dependency advance")
        newer = git(self.outer, "rev-parse", "HEAD")
        projected = composition.derive_merge(self.outer, newer, sealed["head"])
        with self.assertRaisesRegex(WorkflowError, "separate typed authority"):
            owner.require_pin_projection(self.run, self.execution, self.f.coordinator(), newer, projected["tree"])

    def test_stale_outer_before_seal_and_extra_candidate_edit_deny(self):
        prepared = self.prepare()
        self.edit(prepared)
        (self.repo / self.incoming).write_text((self.repo / self.incoming).read_text() + "# unauthorized edit\n")
        with self.assertRaises(WorkflowError):
            self.seal()
        self.edit(prepared)
        (self.outer / "advance").write_text("advanced\n")
        git(self.outer, "add", "-A")
        git(self.outer, "commit", "-qm", "advance")
        with self.assertRaisesRegex(WorkflowError, "aggregate advanced"):
            self.seal()
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.head)

    def test_missing_correction_and_changed_check_owner_deny(self):
        reference = self.declaration["dependencies"][self.driver]["correction_owner"]["correction_seal"]
        self.declaration["dependencies"][self.driver]["correction_owner"]["correction_seal"] = {**reference, "sha256": "f" * 64}
        write(self.path, self.declaration)
        with self.assertRaises(WorkflowError):
            self.prepare()
        self.declaration["dependencies"][self.driver]["correction_owner"]["correction_seal"] = reference
        self.declaration["incoming_drivers"][self.incoming]["check_sha256"] = digest(self.checks[0])
        write(self.path, self.declaration)
        with self.assertRaises(WorkflowError):
            self.prepare()

    def test_projection_archive_missing_after_seal_denies_historical_reader(self):
        prepared = self.prepare()
        self.edit(prepared)
        sealed = self.seal()
        path = (owner._directory(self.run, self.execution, self.dispatch) / "projections"
                / sealed["projection_after"]["intent"]["sha256"] / "intent.json")
        path.unlink()
        with self.assertRaises((WorkflowError, OSError)):
            owner._completed(self.run, self.execution, self.f.coordinator())

    def test_completion_requires_exact_fresh_original_final_and_historical_proof(self):
        prepared = self.prepare()
        self.edit(prepared)
        sealed = self.seal()
        coordinator = self.f.coordinator()
        coordinator.pop("factory_replan_from")
        coordinator["plan_digest"] = engine.sha256_bytes(b"post pin unchanged complete plan\n")
        self.f.basis_value = {**self.f.basis_value, "plan_digest": coordinator["plan_digest"]}
        self.f.basis = engine.canonical_digest(self.f.basis_value)
        write(self.run / "bases" / self.execution / (self.f.basis + ".json"), self.f.basis_value)
        write(engine.coordinator_path(self.run, self.execution), coordinator)
        subprocess.run([sys.executable, "-B", self.incoming], cwd=self.repo, check=True, capture_output=True)
        final, name = self.receipt()
        self.assertEqual(final["target"]["head"], sealed["head"])
        self.assertEqual(final["target"]["tree"], sealed["tree"])
        with mock.patch("workflow_validation.load_plan", return_value=self.f.validation), \
                mock.patch("workflow_validation.verify", return_value=(self.run / name, final)):
            proof = owner.verify_completed_test_pin_completion(self.run, self.execution, self.dispatch, name)
            self.assertEqual(proof["parent"], self.authority["parent"])
            self.assertEqual(proof["original_checks_sha256"], digest(prepared["original_checks"]))
            with self.assertRaisesRegex(WorkflowError, "late pin proof"):
                owner.verify_completed_test_pin_completion(self.run, self.execution, self.dispatch, name, historical=True)
            self.assertEqual(owner.verify_completed_test_pin_completion(self.run, self.execution, self.dispatch, name,
                             admitted=proof, historical=True), proof)
            with self.assertRaises(WorkflowError):
                owner.verify_completed_test_pin_completion(self.run, self.execution, self.dispatch, name,
                    admitted={**proof, "parent": {**proof["parent"], "dispatch_id": "0" * 64}}, historical=True)
            with mock.patch("workflow_validation.verify", return_value=(self.run / self.declaration["failure"]["path"], self.failure)), self.assertRaisesRegex(WorkflowError, "stale"):
                owner.verify_completed_test_pin_completion(self.run, self.execution, self.dispatch, name)

    def test_hidden_index_flag_and_conflicted_projection_deny_without_edit(self):
        git(self.repo, "update-index", "--assume-unchanged", self.incoming)
        with self.assertRaisesRegex(WorkflowError, "hidden flags"):
            self.prepare()
        git(self.repo, "update-index", "--no-assume-unchanged", self.incoming)
        with mock.patch.object(composition, "derive_driver_projection", return_value={"merge_exit_code": 1,
                "merge_output_sha256": "f" * 64, "tree": None, "unresolved_paths": [self.driver]}), \
                self.assertRaisesRegex(WorkflowError, "merge conflict"):
            self.prepare()
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.head)
        self.assertNotIn(owner.MARKER, self.f.coordinator())

    def test_prepare_derivation_intent_cut_resumes_same_identity(self):
        original = composition.derive_driver_projection
        with mock.patch.object(composition, "derive_driver_projection", side_effect=RuntimeError("object derivation cut")), self.assertRaisesRegex(RuntimeError, "derivation cut"):
            self.prepare()
        path, = (owner._directory(self.run, self.execution, self.dispatch) / "projections").glob("*/intent.json")
        intent = path.read_bytes()
        with mock.patch.object(composition, "derive_driver_projection", wraps=original) as derive:
            prepared = self.prepare()
            derive.assert_called_once()
        self.assertEqual(path.read_bytes(), intent)
        self.assertEqual(prepared["revision_id"], self.dispatch)

    def test_hidden_unrelated_dirty_file_cannot_be_omitted_from_candidate(self):
        git(self.repo, "update-index", "--assume-unchanged", "product.py")
        (self.repo / "product.py").write_text("value = 'unreviewed'\n")
        self.assertTrue(engine.clean(self.repo))
        with self.assertRaisesRegex(WorkflowError, "candidate index contains hidden"):
            self.prepare()
        self.assertFalse((owner._directory(self.run, self.execution, self.dispatch) / "projections").exists())
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.head)

    def test_genuine_unrelated_earlier_failure_cannot_authorize_static_stale_pins(self):
        failure, path = self.receipt(env={**os.environ, "LANG": "fixture_failure"})
        self.assertEqual(len(failure["outcomes"]), 1)
        self.assertEqual(failure["outcomes"][0]["id"], "earlier-check")
        reference = {"path": path, "sha256": digest(failure)}
        self.assertEqual(owner._pin_failure(self.run, self.execution, reference), failure)
        self.declaration["failure"] = reference
        self.authority["failure_sha256"] = digest(failure)
        write(self.path, self.declaration)
        with mock.patch.object(composition, "derive_merge") as derive:
            with self.assertRaisesRegex(WorkflowError, "actual failed check"):
                self.prepare()
            derive.assert_not_called()
        self.assertFalse((owner._directory(self.run, self.execution, self.dispatch) / "projections").exists())

    def test_independent_receipt_reader_rejects_wrong_outcome_identity(self):
        malformed = copy.deepcopy(self.failure)
        malformed["outcomes"][-1]["check_sha256"] = "0" * 64
        sha = validation.digest(malformed)
        root = self.run / "execution" / self.execution / "validation"
        path = root / "receipts" / (sha + ".json")
        write(path, malformed)
        write(root / "produced" / (sha + ".json"), {"receipt_sha256": sha, "target_sha256": validation.digest(malformed["target"])})
        with self.assertRaisesRegex(WorkflowError, "exact independent acceptance"):
            owner._pin_failure(self.run, self.execution, {"path": str(path.relative_to(self.run)), "sha256": digest(malformed)})

    def test_wrong_edge_extra_mismatch_and_unbound_console_deny_before_derivation(self):
        baseline = copy.deepcopy(self.cause)
        mutations = [lambda value: value["mismatches"].append({"path": "unrelated.py", "expected": "a" * 64, "actual": "b" * 64}),
                     lambda value: value["mismatches"][0].update(path="unrelated.py"),
                     lambda value: value["console_reconstruction"].update(sha256="0" * 64)]
        for mutate in mutations:
            self.cause = copy.deepcopy(baseline)
            mutate(self.cause)
            write(self.run / self.cause_reference["path"], self.cause)
            self.cause_event_sha = engine.sha256_bytes((self.run / self.cause_reference["path"]).read_bytes())
            self.declaration["causal_evidence"] = {**self.cause_reference, "sha256": digest(self.cause)}
            write(self.path, self.declaration)
            with self.subTest(cause=self.cause), mock.patch.object(composition, "derive_merge") as derive:
                with self.assertRaisesRegex(WorkflowError, "causal"):
                    self.prepare()
                derive.assert_not_called()
        self.assertFalse((owner._directory(self.run, self.execution, self.dispatch) / "projections").exists())

    def test_omitted_actual_direct_mismatch_denies_with_genuine_failed_receipt(self):
        (self.repo / self.stable_input).write_text("# additional independent drift\n")
        git(self.repo, "commit", "-qam", "fixture: second direct input drift")
        failure, path = self.receipt()
        self.assertEqual(owner._pin_failure(self.run, self.execution, {"path": path, "sha256": digest(failure)}), failure)
        self.cause["head"] = failure["target"]["head"]
        write(self.run / self.cause_reference["path"], self.cause)
        self.cause_event_sha = engine.sha256_bytes((self.run / self.cause_reference["path"]).read_bytes())
        self.declaration["causal_evidence"] = {**self.cause_reference, "sha256": digest(self.cause)}
        # The actual driver stops at the first mismatch, so the observed stdout
        # still binds while the omitted second Git input must independently deny.
        self.assertEqual(failure["outcomes"][-1]["output_sha256"], self.failure["outcomes"][-1]["output_sha256"])
        with self.assertRaisesRegex(WorkflowError, "undeclared edge"):
            owner._pin_cause(self.run, self.execution, self.declaration, failure, self.checks, self.repo, ".", self.peer._load_event())

    def test_projection_undeclared_direct_input_drift_denies_before_payload(self):
        (self.outer / self.stable_input).write_text("# ordinary aggregate input advance\n")
        git(self.outer, "commit", "-qam", "fixture: unrelated input advance")
        self.declaration["aggregate_head"] = git(self.outer, "rev-parse", "HEAD")
        write(self.path, self.declaration)
        before = git(self.repo, "rev-parse", "HEAD")
        with self.assertRaisesRegex(WorkflowError, "projected direct-input map"):
            self.prepare()
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), before)
        self.assertTrue(engine.clean(self.repo))
        directory = owner._directory(self.run, self.execution, self.dispatch)
        self.assertEqual(len(list((directory / "projections").glob("*/result.json"))), 1)
        self.assertFalse((directory / "prepare.json").exists())

    def test_exact_raw_causal_copy_preserves_distinct_semantic_identity(self):
        source = self.run / self.cause_reference["path"]
        raw = source.read_bytes()
        self.assertNotEqual(digest(self.cause), engine.sha256_bytes(raw))
        copied = self.run / "evidence/original-causal-copy.json"
        copied.write_bytes(raw)
        copied.chmod(0o600)
        self.declaration["causal_evidence"] = {"path": str(copied.relative_to(self.run)), "sha256": digest(self.cause)}
        write(self.path, self.declaration)
        prepared = self.prepare()
        self.assertEqual(prepared["declaration"]["causal_evidence"], self.declaration["causal_evidence"])
        self.assertEqual(source.read_bytes(), copied.read_bytes())

    def test_semantic_only_or_wrong_event_key_cannot_authorize_causal_bytes(self):
        for event in ({"evidence_digests": {"causal_binding": "sha256:" + digest(self.cause)}},
                      {"evidence_digests": {"unrelated": "sha256:" + self.cause_event_sha}}):
            with self.subTest(event=event), mock.patch.object(self.peer, "_load_event", return_value=event), \
                    mock.patch.object(composition, "derive_merge") as derive:
                with self.assertRaisesRegex(WorkflowError, "raw byte identity"):
                    self.prepare()
                derive.assert_not_called()
        self.assertFalse((owner._directory(self.run, self.execution, self.dispatch) / "projections").exists())

    def test_semantically_equal_whitespace_drift_denies_prepare_and_historical_read(self):
        path = self.run / self.cause_reference["path"]
        original = path.read_bytes()
        path.write_bytes(original + b" \n")
        self.assertEqual(read(path), self.cause)
        with mock.patch.object(composition, "derive_merge") as derive:
            with self.assertRaisesRegex(WorkflowError, "raw byte identity"):
                self.prepare()
            derive.assert_not_called()
        path.write_bytes(original)
        prepared = self.prepare()
        self.edit(prepared)
        self.seal()
        path.write_bytes(original + b"\n")
        with self.assertRaisesRegex(WorkflowError, "raw byte identity"):
            owner._completed(self.run, self.execution, self.f.coordinator())


class DirectInputGitTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="pin-direct-input-fixture-")
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name).resolve()
        git(self.repo, "init", "-q", "-b", "fixture")
        git(self.repo, "config", "user.name", "Test Owner")
        git(self.repo, "config", "user.email", "fixture@example.invalid")

    def inputs(self, sizes):
        values = {}
        for name, size in sizes.items():
            prefix, suffix = b'{"payload":"', b'"}\n'
            raw = prefix + b"x" * (size - len(prefix) - len(suffix)) + suffix
            (self.repo / name).write_bytes(raw)
            values[name] = engine.sha256_bytes(raw)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "fixture: exact regular data inputs")
        return git(self.repo, "rev-parse", "HEAD"), ("FROZEN_INPUTS = " + repr(values) + "\n").encode()

    def test_actual_sized_json_inputs_are_readable_but_never_editable_payloads(self):
        from workflow_revision_retirement import ArchiveIneligible
        head, raw = self.inputs({"openapi.json": 2179905, "domain.schema.json": 1164521,
                                 "deployment-schema.json": 1164521})
        self.assertEqual(owner._pin_direct_mismatches(self.repo, head, raw, "."), [])
        with self.assertRaises(ArchiveIneligible):
            owner._pin_blob(self.repo, head, "openapi.json")
        self.assertTrue(engine.clean(self.repo))

    def test_readonly_per_input_and_combined_bounds_remain_fail_closed(self):
        from workflow_revision_retirement import ArchiveIneligible
        head, raw = self.inputs({"at-limit.json": 4 * 1024 * 1024})
        self.assertEqual(owner._pin_direct_mismatches(self.repo, head, raw, "."), [])
        head, raw = self.inputs({"over-limit.json": 4 * 1024 * 1024 + 1})
        with self.assertRaises(ArchiveIneligible):
            owner._pin_direct_mismatches(self.repo, head, raw, ".")
        head, raw = self.inputs({f"combined-{index}.json": 4 * 1024 * 1024 for index in range(8)})
        with self.assertRaisesRegex(WorkflowError, "bytes exceed"):
            owner._pin_direct_mismatches(self.repo, head, raw, ".")
        self.assertTrue(engine.clean(self.repo))


class LiteralPinTests(unittest.TestCase):
    def test_direct_input_limits_stop_before_unbounded_traversal(self):
        raw = ("FROZEN_INPUTS = " + repr({f"input-{n}.py": "a" * 64 for n in range(257)}) + "\n").encode()
        with mock.patch.object(owner, "_pin_blob") as blob:
            with self.assertRaisesRegex(WorkflowError, "count exceeds"):
                owner._pin_direct_mismatches(None, "fixture", raw, ".")
            blob.assert_not_called()
        content = b"x" * (1024 * 1024)
        sha = engine.sha256_bytes(content)
        raw = ("FROZEN_INPUTS = " + repr({f"input-{n}.py": sha for n in range(40)}) + "\n").encode()
        with mock.patch.object(owner, "_pin_blob", return_value=({"sha256": sha}, content)) as blob:
            with self.assertRaisesRegex(WorkflowError, "bytes exceed"):
                owner._pin_direct_mismatches(None, "fixture", raw, ".")
            self.assertEqual(blob.call_count, 32)

    def test_exact_unicode_offsets_and_unaffected_tokens(self):
        raw = ("# α\nFROZEN_INPUTS = {'tests/a.py': '" + "a" * 64 + "', 'tests/b.py': \"" + "b" * 64 + "\"}\n").encode()
        result, spans = owner._pin_transform(raw, {"tests/a.py": {"before": "a" * 64, "after": "c" * 64}})
        self.assertEqual(result, raw.replace(b"a" * 64, b"c" * 64))
        self.assertEqual(raw[spans[0]["start"]:spans[0]["end"]], b"a" * 64)

    def test_computed_duplicate_alias_and_mutating_maps_deny(self):
        base = "FROZEN_INPUTS = {'a.py': '" + "a" * 64 + "'}\n"
        candidates = [base + "FROZEN_INPUTS.update({})\n", base + "alias = FROZEN_INPUTS\n", base + "del FROZEN_INPUTS\n",
            base + "reader = FROZEN_INPUTS.get\nreader.__self__.clear()\n",
            base + "FROZEN_INPUTS.get.__self__.update({})\n",
            base + "FROZEN_INPUTS['a.py'] = '" + "b" * 64 + "'\n", base + base,
            "FROZEN_INPUTS = {'a.py': 'a' * 64}\n", base.replace("}", ", 'a.py': '" + "b" * 64 + "'}")]
        for raw in candidates:
            with self.subTest(raw=raw), self.assertRaises(WorkflowError):
                owner._pin_transform(raw.encode(), {"a.py": {"before": "a" * 64, "after": "c" * 64}})


if __name__ == "__main__":
    unittest.main()
