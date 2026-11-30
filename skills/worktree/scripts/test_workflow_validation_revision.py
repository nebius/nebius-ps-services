"""Real Git mechanical baseline revision; native exits are fixture observations."""

from test_workflow_fixture import phase_checkpoint
from workflow_phase import current as phase_current

import copy
from pathlib import Path
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_impact as impact
import workflow_revision as revision
import workflow_validation_revision as mechanical
import test_workflow_execution as fixtures
from workflow_publication import _basis
from workflow_state import digest, read, write
from test_workflow_design_revision import RevisionFixture, git, fixture_replan_future


class ValidationRevisionFixture(RevisionFixture):
    original = b'# retain this comment\nvalue=1\n'
    formatted = b'# retain this comment\nvalue = 1\n'
    name = "tests/formatting.py"

    def setUp(self):
        seal = engine.seal_tdd_base
        prepare = fixtures.GitLifecycleTests.prepare
        def prepare_claims(fixture):
            if getattr(self, "extra_claim", None):
                fixture.plan.write_text(fixture.plan.read_text().replace(
                    "- Write claims: exact: src/a.py",
                    "- Write claims: exact: src/a.py; " + self.extra_claim))
            return prepare(fixture)
        def add_baseline(run, execution, message):
            coordinator = engine._load_coordinator(run, execution)
            integration = Path(coordinator["integration_worktree"])
            (integration / self.name).write_bytes(self.original)
            (integration / "tests/formatting.toml").write_text('line-length = 88\n')
            return seal(run, execution, message)
        with mock.patch.object(engine, "seal_tdd_base", side_effect=add_baseline), \
                mock.patch.object(fixtures.GitLifecycleTests, "prepare", prepare_claims):
            super().setUp()
        self.tool = self.root / "fixture-formatter"
        self.tool.write_bytes(b"fixture formatter identity; never executed\n")
        self.observation = self.run_dir / "evidence/format-observation.json"
        write(self.observation, {"baseline": "failed", "formatted": "passed", "fixture": True})
        self.formatter_path = self.run_dir / "evidence/formatter.json"
        self.formatter = {
            "schema": mechanical.DECLARATION,
            "files": {self.name: {"before": {"mode": "100644", "sha256": engine.sha256_bytes(self.original)},
                                   "formatted_sha256": engine.sha256_bytes(self.formatted)}},
            "formatter": {"name": "fixture-formatter", "version": "1", "argv": ["format", "stdin"],
                          "executable": {"path": str(self.tool), "sha256": engine.sha256_bytes(self.tool.read_bytes())},
                          "configs": {"tests/formatting.toml": engine.sha256_bytes(
                              (self.integration / "tests/formatting.toml").read_bytes())}},
            "evidence": {"path": str(self.observation), "sha256": engine.sha256_bytes(self.observation.read_bytes())},
        }
        write(self.formatter_path, self.formatter)

    def classify(self, coordinator):
        from test_repair_control import failure_payload
        payload = failure_payload(proposed="VALIDATION_DEFECT")
        checkpoint = {"run_id": self.run_dir.name, "project_id": read(self.run_dir / "run.json")["project_id"],
                      "current_execution": "FEAT-001", "checkpoint_id": "checkpoint-0099",
                      "current_phase": "sdlc-validate-codes", "status": "running", "fingerprint_ids": [
                          *[key + ":sha256:" + value for key, value in self.before.items()],
                          "plan:sha256:" + coordinator["plan_digest"], "basis:sha256:" + self.old_basis]}
        phase_checkpoint(self.run_dir, checkpoint)
        write(self.run_dir / "checkpoints/checkpoint-0099.json", checkpoint)
        write(self.run_dir / "checkpoints/latest.json", {"checkpoint_id": "checkpoint-0099",
                                                        "path": "checkpoints/checkpoint-0099.json"})
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            payload.pop(key)
        with mock.patch("workflow_transition.runtime_session_identity", return_value=self.session):
            self.event = self.repair.capture_worker_failure(
                self.run_dir, "FEAT-001", "WAVE-001", "TASK-001", read(self.result)["receipt_sha256"], payload)["event"]
            self.classification = self.repair.classify_failure(
                self.run_dir, "FEAT-001", self.event["event_id"])["classification"]
            self.dispatch = self.repair.begin_remediation(
                self.run_dir, "FEAT-001", self.classification["classification_id"], "localized",
                "Restore baseline formatting without changing semantics or acceptance.",
                "evidence/format-observation.json")["attempt"]

    def prepare_revision(self, helper_review=None):
        return revision.prepare_validation_revision(
            self.run_dir, "FEAT-001", self.classification["classification_id"], self.dispatch["dispatch_id"],
            [self.termination], self.formatter_path, self.session, helper_review=helper_review)

    def review(self, prepared, content=None):
        (self.integration / self.name).write_bytes(self.formatted if content is None else content)
        self.review_path = self.run_dir / "evidence/validation-review.json"
        write(self.review_path, {
            "schema": mechanical.REVIEW, "prepare_sha256": prepared["sha256"],
            "formatter_sha256": digest(prepared["formatter"]),
            "files": {self.name: {"before": prepared["validation_files"][self.name],
                                   "after": {"mode": "100644", "sha256": engine.sha256_bytes(
                                       (self.integration / self.name).read_bytes())}}},
            "criteria_unchanged": True, "diff_reviewed": True, "source_semantics_unchanged": True,
            "reason": "Exact whitespace-only correction; no source introspection or pragma changes.",
        })

    def seal(self):
        return revision.seal_validation_revision(self.run_dir, "FEAT-001", self.dispatch["dispatch_id"],
                                                 self.review_path, "style: restore baseline formatting", self.session)

    def replan(self, *, allocate=True):
        original = self.fixture.plan.read_text()
        replacement = self.fixture.plan.with_name("FEAT-001.plan.v2.md")
        replacement.write_text(original.replace("Plan v1", "Plan v2") + "### TASK-002"
                               + original.split("### TASK-001", 1)[1])
        replacement.with_suffix(".md.lock").write_text("locked\n")
        fixture_replan_future(self.run_dir, "FEAT-001", replacement, 1)
        if allocate:
            return engine.prepare_wave(self.run_dir, "FEAT-001", "WAVE-002")[0]


class ValidationRevisionTests(ValidationRevisionFixture):
    def test_exact_baseline_seal_retains_candidate_and_dispatches_fresh_task(self):
        receipt = self.result.read_bytes()
        prepared = self.prepare_revision()
        self.assertEqual(self.prepare_revision(), prepared)
        self.assertEqual(revision.observe_pending_revision(self.run_dir, "FEAT-001"), prepared)
        with self.assertRaises(engine.ExecutionError):
            fixture_replan_future(self.run_dir, "FEAT-001", self.fixture.plan, 1)
        self.review(prepared)
        sealed = self.seal()
        self.assertEqual(self.seal(), sealed)
        coordinator = read(engine.coordinator_path(self.run_dir, "FEAT-001"))
        self.assertEqual(coordinator.get("baseline_validation_revisions"), [sealed["sha256"]])
        self.assertEqual(coordinator.get("validation_revisions", []), [])
        self.assertEqual(_basis(self.run_dir, "FEAT-001"), self.old_basis)
        self.assertEqual(git(self.integration, "diff-tree", "--no-commit-id", "--name-only", "-r", sealed["head"]), self.name)
        self.assertEqual(self.spec_digests(), self.before)
        self.assertEqual(self.candidate.read_bytes(), self.candidate_bytes)
        self.assertEqual(self.result.read_bytes(), receipt)
        self.assertEqual(read(engine.assignment_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")), self.original_assignment)
        fresh = self.replan()
        self.assertEqual(fresh["base_head"], sealed["head"])
        self.assertNotEqual(fresh["basis_sha256"], self.old_basis)
        coordinator = read(engine.coordinator_path(self.run_dir, "FEAT-001"))
        self.assertEqual(coordinator.get("baseline_validation_revisions"), [sealed["sha256"]])
        self.assertEqual(coordinator.get("validation_revisions", []), [])

    def test_formatter_semantics_comments_and_claimed_review_are_checked(self):
        for changed in (b'value = 2\n', b'# different comment\nvalue = 1\n'):
            with self.subTest(changed=changed):
                self.formatter["files"][self.name]["formatted_sha256"] = engine.sha256_bytes(changed)
                write(self.formatter_path, self.formatter)
                # Preparation is one-shot; compare the pure semantic guard before
                # using the real transaction with a forged "review passed" below.
                self.assertNotEqual(mechanical.semantics(self.original), mechanical.semantics(changed))
        self.formatter["files"][self.name]["formatted_sha256"] = engine.sha256_bytes(b'value = 2\n')
        write(self.formatter_path, self.formatter)
        prepared = self.prepare_revision()
        self.review(prepared, b'value = 2\n')
        index = git(self.integration, "write-tree")
        with self.assertRaisesRegex(engine.ExecutionError, "semantics|comment"):
            self.seal()
        self.assertEqual(git(self.integration, "write-tree"), index)
        self.assertEqual(git(self.integration, "rev-parse", "HEAD"), self.tdd)

    def test_tool_config_and_unrelated_index_drift_prevent_commit(self):
        prepared = self.prepare_revision()
        self.review(prepared)
        for path in (self.tool, self.integration / "tests/formatting.toml", self.observation):
            with self.subTest(path=path.name):
                before = path.read_bytes()
                path.write_bytes(before + b'\n')
                with self.assertRaises((engine.ExecutionError, ValueError)):
                    self.seal()
                path.write_bytes(before)
        unrelated = self.integration / "README.md"
        original = unrelated.read_bytes()
        unrelated.write_bytes(original + b'\nextra\n')
        git(self.integration, "add", "-A")
        unrelated.write_bytes(original)
        index = git(self.integration, "write-tree")
        with self.assertRaises(engine.ExecutionError):
            self.seal()
        self.assertEqual(git(self.integration, "write-tree"), index)

    def test_formatter_declaration_rejects_wrong_baseline_and_protected_scope(self):
        original = copy.deepcopy(self.formatter)
        coordinator = read(engine.coordinator_path(self.run_dir, "FEAT-001"))
        bad_before = copy.deepcopy(original)
        bad_before["files"][self.name]["before"]["sha256"] = "0" * 64
        unchanged = copy.deepcopy(original)
        unchanged["files"][self.name]["formatted_sha256"] = unchanged["files"][self.name]["before"]["sha256"]
        protected = copy.deepcopy(original)
        protected["files"] = {"docs/requirements.md": original["files"][self.name]}
        escaped = copy.deepcopy(original)
        escaped["files"] = {"../formatting.py": original["files"][self.name]}
        for value in (bad_before, unchanged, protected, escaped):
            with self.subTest(value=value["files"]):
                write(self.formatter_path, value)
                with self.assertRaises(engine.ExecutionError):
                    self.prepare_revision()
                self.assertEqual(read(engine.coordinator_path(self.run_dir, "FEAT-001")), coordinator)
        write(self.formatter_path, original)
        authority = revision._authority
        def unrelated_receipt(*args, **kwargs):
            return {**authority(*args, **kwargs), "worker_result_receipt_sha256": "f" * 64}
        with mock.patch.object(revision, "_authority", side_effect=unrelated_receipt), \
                self.assertRaisesRegex(engine.ExecutionError, "exact retained blocked result"):
            self.prepare_revision()
        self.assertEqual(read(engine.coordinator_path(self.run_dir, "FEAT-001")), coordinator)

    def test_interrupted_commit_replays_without_second_commit(self):
        prepared = self.prepare_revision()
        self.review(prepared)
        save = revision._save
        def interrupt(path, value):
            if path.name == "sealed.json":
                raise RuntimeError("fixture interrupted after commit")
            return save(path, value)
        with mock.patch.object(revision, "_save", side_effect=interrupt), self.assertRaises(RuntimeError):
            self.seal()
        head = git(self.integration, "rev-parse", "HEAD")
        self.assertNotEqual(head, self.tdd)
        self.assertEqual(self.seal()["head"], head)
        self.assertEqual(self.seal()["head"], head)

    def test_candidate_drift_and_hidden_index_flags_deny_before_effects(self):
        prepared = self.prepare_revision()
        self.review(prepared)
        self.candidate.write_bytes(self.candidate_bytes + b'\n# unexpected writer\n')
        with self.assertRaisesRegex(engine.ExecutionError, "candidate changed"):
            self.seal()
        self.candidate.write_bytes(self.candidate_bytes)
        git(self.integration, "update-index", "--assume-unchanged", "README.md")
        original = (self.integration / "README.md").read_bytes()
        (self.integration / "README.md").write_bytes(original + b'\nhidden change\n')
        with self.assertRaisesRegex(engine.ExecutionError, "index flags"):
            self.seal()
        self.assertEqual(git(self.integration, "rev-parse", "HEAD"), self.tdd)

    def test_sealed_validation_history_supports_counted_between_waves_child(self):
        from test_repair_control import failure_payload
        from workflow_revision_retirement import observe_sealed_termination
        prepared = self.prepare_revision()
        self.review(prepared)
        self.seal()
        self.replan(allocate=False)
        coordinator = engine._load_coordinator(self.run_dir, "FEAT-001")
        payload = failure_payload(proposed="VALIDATION_DEFECT", lifecycle="between_waves",
            commit=coordinator["integration_head"], component="revision-retirement", operation="wave-prepare",
            independent="A distinct coordinator archive boundary failed after mechanical revision sealed.")
        payload.update(phase="sdlc-implement-plan", fingerprints={
            **{key: "sha256:" + value for key, value in self.spec_digests().items()},
            "plan": "sha256:" + coordinator["plan_digest"], "basis": "sha256:" + _basis(self.run_dir, "FEAT-001")})
        checkpoint = {**phase_current(self.run_dir, "FEAT-001"), "checkpoint_id": "checkpoint-0100",
                      "current_phase": "sdlc-implement-plan",
                      "fingerprint_ids": [key + ":" + value for key, value in payload["fingerprints"].items()]}
        phase_checkpoint(self.run_dir, checkpoint)
        write(self.run_dir / "checkpoints/checkpoint-0100.json", checkpoint)
        write(self.run_dir / "checkpoints/latest.json", {"checkpoint_id": "checkpoint-0100",
                                                        "path": "checkpoints/checkpoint-0100.json"})
        with mock.patch("workflow_revision_retirement.observe_sealed_termination",
                        wraps=observe_sealed_termination) as historical, \
                mock.patch("workflow_reconcile.observe_termination",
                           side_effect=AssertionError("sealed proof cannot be freshly admitted")):
            event = self.repair.record_failure_event(self.run_dir, payload)["event"]
            classification = self.repair.classify_failure(self.run_dir, "FEAT-001", event["event_id"])["classification"]
            child = self.repair.begin_remediation(self.run_dir, "FEAT-001", classification["classification_id"],
                "localized", "Preserve retained candidates at their owner.", "evidence/fixture-retirement")
        self.assertEqual(historical.call_count, 2)
        self.assertEqual(child["attempt"]["ordinal"], 1)
        self.assertEqual(child["control"]["feature_dispatches"], 2)
        completed = self.repair.complete_remediation(self.run_dir, "FEAT-001", child["attempt"]["dispatch_id"],
                                                    "succeeded", "evidence/fixture-retirement-verified")
        self.assertEqual(completed["resumed_dispatch_id"], self.dispatch["dispatch_id"])
        # Synthetic owner rotation exercises historical proof replay only; it
        # does not claim native session creation or fresh termination admission.
        import hashlib
        import os
        run_path = self.run_dir / "run.json"
        current = read(run_path)
        successor = "deterministic-validation-successor"
        write(run_path, {**current, "coordinator_session_sha256": hashlib.sha256(successor.encode()).hexdigest()})
        try:
            with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": successor}):
                _, _, admitted = observe_sealed_termination(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
                self.assertNotEqual(admitted["observer_session_hash"], hashlib.sha256(successor.encode()).hexdigest())
        finally:
            write(run_path, current)

    def test_reviewed_helper_closure_enters_revision_without_worker_recovery(self):
        import workflow_support_revision as support
        coordinator = engine._load_coordinator(self.run_dir, "FEAT-001")
        old = read(self.run_dir / "bases/FEAT-001" / (self.old_basis + ".json"))
        identities = copy.deepcopy(old["identities"])
        changed = str(Path(support.__file__).with_name("workflow_revision.py"))
        identities[changed] = "f" * 64
        review_path = self.run_dir / "context/validation-helper-review.json"
        write(review_path, {
            "schema": support.REVIEW, "old_basis_sha256": self.old_basis,
            "old_assignment_digest": self.assignment["assignment_digest"],
            "worker_result_receipt_sha256": read(self.result)["receipt_sha256"],
            "candidate_sha256": digest(support._candidate(coordinator, self.assignment)),
            "files": {changed: {"before": old["identities"][changed], "after": identities[changed]}},
            "code_review": "passed", "security_review": "passed",
            "checks": [{"command": "fixture reviewed helper check", "outcome": "passed"}],
        })
        pointer = (self.run_dir / "objective-impact/execution/FEAT-001.json").read_bytes()
        with mock.patch.object(impact, "_identity_files", return_value=identities):
            with self.assertRaises(engine.ExecutionError):
                self.prepare_revision()
            reviewed = read(review_path)
            write(review_path, {**reviewed, "security_review": "pending"})
            with self.assertRaises(engine.ExecutionError) as denied:
                self.prepare_revision(review_path)
            self.assertEqual(getattr(denied.exception, "code", None), "SUPPORT_REVISION_INVALID")
            write(review_path, reviewed)
            prepared = self.prepare_revision(review_path)
            self.assertEqual(self.prepare_revision(review_path), prepared)
            self.assertEqual(revision.observe_pending_revision(self.run_dir, "FEAT-001"), prepared)
            self.review(prepared)
            sealed = self.seal()
            self.assertEqual(self.seal(), sealed)
            self.assertEqual((self.run_dir / "objective-impact/execution/FEAT-001.json").read_bytes(), pointer)
            self.assertEqual(self.candidate.read_bytes(), self.candidate_bytes)
            self.assertEqual(read(engine.task_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001"))["attempt"], 1)
            self.assertEqual(self.replan()["base_head"], sealed["head"])


class AllocatedClaimTests(unittest.TestCase):
    def test_exact_and_prefix_worker_claims_deny_before_preparation(self):
        for claim in ("exact: tests/formatting.py", "prefix: tests"):
            with self.subTest(claim=claim):
                case = ValidationRevisionTests()
                case.extra_claim = claim
                try:
                    case.setUp()
                    path = engine.coordinator_path(case.run_dir, "FEAT-001")
                    before = path.read_bytes()
                    with self.assertRaisesRegex(engine.ExecutionError, "allocated worker claim"):
                        case.prepare_revision()
                    self.assertEqual(path.read_bytes(), before)
                    self.assertFalse((revision._directory(case.run_dir, "FEAT-001",
                        case.dispatch["dispatch_id"], "validation") / "prepare.json").exists())
                finally:
                    case.doCleanups()


class LocalImportOrderRevisionTests(ValidationRevisionFixture):
    name = "tests/test_import_order.py"
    original = (b'# retain this comment\ndef test_profile():\n'
                b'    from product.profile import Profile\n\n'
                b'    from product.contracts import Registry\n\n'
                b'    assert Profile is not Registry\n')
    formatted = (b'# retain this comment\ndef test_profile():\n'
                 b'    from product.contracts import Registry\n'
                 b'    from product.profile import Profile\n\n'
                 b'    assert Profile is not Registry\n')

    def declare_import_order(self):
        self.formatter["local_import_order"] = {self.name: ["test_profile"]}
        write(self.formatter_path, self.formatter)

    def import_review(self, prepared):
        self.review(prepared)
        value = read(self.review_path)
        self.effects_path = self.run_dir / "evidence/import-effects.json"
        self.source_proof = self.run_dir / "evidence/import-source-review.json"
        write(self.source_proof, {"fixture": "synthetic TDD review; no product or native qualification"})
        write(self.effects_path, {
            "schema": mechanical.IMPORT_REVIEW, "formatter_sha256": digest(self.formatter),
            "files": value["files"], "functions": self.formatter["local_import_order"],
            "reviewer_role": "sdlc-tdd", "test_inventory_unchanged": True,
            "import_effects": {self.name: {"test_profile": {
                "reason": "Fixture review of unchanged imports; this test proves owner binding only.",
                "evidence": [{"path": str(self.source_proof),
                              "sha256": engine.sha256_bytes(self.source_proof.read_bytes())}],
            }}},
        })
        value["local_import_order_review"] = {
            "path": str(self.effects_path), "sha256": engine.sha256_bytes(self.effects_path.read_bytes())}
        write(self.review_path, value)

    def test_explicit_import_permutation_seals_and_replays_with_retained_history(self):
        original_receipt = self.result.read_bytes()
        original_control = read(self.run_dir / "repairs/FEAT-001/repair-control.json")
        self.declare_import_order()
        prepared = self.prepare_revision()
        self.import_review(prepared)
        sealed = self.seal()
        self.assertEqual(self.seal(), sealed)
        self.assertEqual(self.result.read_bytes(), original_receipt)
        self.assertEqual(self.candidate.read_bytes(), self.candidate_bytes)
        self.assertEqual(read(self.run_dir / "repairs/FEAT-001/repair-control.json"), original_control)
        self.assertEqual(read(engine.assignment_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")),
                         self.original_assignment)
        self.assertEqual(_basis(self.run_dir, "FEAT-001"), self.old_basis)
        self.assertNotEqual(mechanical.semantics(self.original), mechanical.semantics(self.formatted))

    def test_import_permutation_without_declaration_cannot_seal(self):
        prepared = self.prepare_revision()
        self.review(prepared)
        with self.assertRaisesRegex(engine.ExecutionError, "semantics"):
            self.seal()
        self.assertEqual(git(self.integration, "rev-parse", "HEAD"), self.tdd)

    def test_import_effects_review_and_evidence_are_exact_before_commit(self):
        self.declare_import_order()
        prepared = self.prepare_revision()
        self.review(prepared)
        with self.assertRaisesRegex(engine.ExecutionError, "review"):
            self.seal()
        self.import_review(prepared)
        good = read(self.effects_path)
        review = read(self.review_path)
        for key, replacement in (("formatter_sha256", "0" * 64), ("files", {}),
                                 ("functions", {}), ("reviewer_role", "worker"),
                                 ("test_inventory_unchanged", False), ("import_effects", {})):
            with self.subTest(key=key):
                write(self.effects_path, {**good, key: replacement})
                write(self.review_path, {**review, "local_import_order_review": {
                    "path": str(self.effects_path), "sha256": engine.sha256_bytes(self.effects_path.read_bytes())}})
                with self.assertRaises(engine.ExecutionError):
                    self.seal()
                self.assertEqual(git(self.integration, "rev-parse", "HEAD"), self.tdd)
        write(self.effects_path, good)
        write(self.review_path, review)
        for path in (self.effects_path, self.source_proof, self.tool, self.observation,
                     self.integration / "tests/formatting.toml"):
            with self.subTest(path=path.name):
                before = path.read_bytes()
                path.write_bytes(before + b'\n')
                with self.assertRaises(engine.ExecutionError):
                    self.seal()
                path.write_bytes(before)
        changed = copy.deepcopy(review)
        changed["files"][self.name]["after"]["mode"] = "100755"
        write(self.review_path, changed)
        with self.assertRaises(engine.ExecutionError):
            self.seal()
        self.assertEqual(git(self.integration, "rev-parse", "HEAD"), self.tdd)


class PythonFormattingSemanticsTests(unittest.TestCase):
    def test_growing_file_cannot_escape_the_hash_bound(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory(prefix="validation-hash-bound-") as directory:
            path = Path(directory) / "input"
            path.write_bytes(b"one")
            original_stat, original_fstat = Path.stat, os.fstat
            inode = original_stat(path).st_ino
            grown = False
            def grow(value):
                nonlocal grown
                if value.st_ino == inode and not grown:
                    grown = True
                    with path.open("ab") as stream:
                        stream.write(b"content beyond the declared bound")
                return value
            def observe_path(target, *args, **kwargs):
                value = original_stat(target, *args, **kwargs)
                return grow(value) if target == path and kwargs.get("follow_symlinks", True) else value
            with mock.patch.object(Path, "stat", observe_path), \
                    mock.patch.object(os, "fstat", side_effect=lambda fd: grow(original_fstat(fd))), \
                    self.assertRaises(engine.ExecutionError):
                mechanical._hash_file(path, maximum=3)

    def test_type_comments_and_pragma_attachment_are_not_erased(self):
        for before, after in ((b'x = 1 # type: int\n', b'x = 1 # type: str\n'),
                              (b'x = 1 # noqa\ny = 2\n', b'x = 1\ny = 2 # noqa\n'),
                              (b'# fmt: off\nx = 1\ny = 2\n', b'x = 1\n# fmt: off\ny = 2\n')):
            self.assertNotEqual(mechanical.semantics(before), mechanical.semantics(after))
        with self.assertRaises(engine.ExecutionError):
            mechanical.semantics(b'return 42\n')

    def test_exact_local_import_permutation_keeps_other_ast_and_comment_anchors(self):
        old, new = LocalImportOrderRevisionTests.original, LocalImportOrderRevisionTests.formatted
        self.assertNotEqual(mechanical.semantics(old), mechanical.semantics(new))
        mechanical._import_order_equivalent(old, new, ["test_profile"])
        for changed in (new.replace(b' is not ', b' is '),
                        new.replace(b'product.profile', b'product.other'),
                        new.replace(b'import Profile', b'import Profile as Other'),
                        new.replace(b'import Registry', b'import Registry, Other'),
                        new.replace(b'    from product.profile import Profile\n', b''),
                        new.replace(b'def test_profile():', b'@changed\ndef test_profile():'),
                        new.replace(b'# retain this comment', b'# changed comment')):
            with self.subTest(changed=changed), self.assertRaises(engine.ExecutionError):
                mechanical._import_order_equivalent(old, changed, ["test_profile"])
        # An undeclared second test remains exact, even when its imports match.
        other_old = old.replace(b'test_profile', b'test_other')
        other_new = new.replace(b'test_profile', b'test_other')
        with self.assertRaises(engine.ExecutionError):
            mechanical._import_order_equivalent(old + other_old, new + other_new, ["test_profile"])
        with self.assertRaises(engine.ExecutionError):
            mechanical._import_order_equivalent(old, old, ["test_profile"])

    def test_local_import_scope_rejects_unknown_duplicate_and_non_test_selection(self):
        good = {"files": {"tests/test_example.py": {}},
                "local_import_order": {"tests/test_example.py": ["test_profile"]}}
        self.assertEqual(mechanical._import_scope(good), good["local_import_order"])
        for selected in ({}, {"tests/missing.py": ["test_profile"]},
                         {"tests/test_example.py": []}, {"tests/test_example.py": ["helper"]},
                         {"tests/test_example.py": ["test_profile", "test_profile"]}):
            with self.subTest(selected=selected), self.assertRaises(engine.ExecutionError):
                mechanical._import_scope({**good, "local_import_order": selected})
        with self.assertRaises(engine.ExecutionError):
            mechanical._import_scope({"files": {"src/test_example.py": {}},
                                      "local_import_order": {"src/test_example.py": ["test_profile"]}})

    def test_import_permutation_never_crosses_scope_or_execution_boundaries(self):
        old, new = LocalImportOrderRevisionTests.original, LocalImportOrderRevisionTests.formatted
        for content in (old.replace(b'def test_profile():', b'async def test_profile():'),
                        old.replace(b'    from product.profile', b'    "docstring"\n    from product.profile'),
                        old.replace(b'    from product.profile', b'    before()\n    from product.profile'),
                        old.replace(b'    from product.profile', b'    from .profile'),
                        old.replace(b'import Profile', b'import *'),
                        old.replace(b'import Registry', b'import Registry as Profile'),
                        old.replace(b'import Profile', b'import Profile  # noqa: I001'),
                        old.replace(b'\n\n    from product.contracts', b'\n    # fixed pragma\n    from product.contracts'),
                        old + old):
            with self.subTest(content=content), self.assertRaises(engine.ExecutionError):
                mechanical._import_order_equivalent(content, new, ["test_profile"])
        for prefix in (b'class Example:\n', b'def outer():\n'):
            nested = prefix + b''.join(b'    ' + line for line in old.splitlines(keepends=True))
            with self.assertRaises(engine.ExecutionError):
                mechanical._import_order_equivalent(nested, new, ["test_profile"])
        # Moving a pragma off the selected block is not ordinary formatting.
        with self.assertRaises(engine.ExecutionError):
            mechanical._import_order_equivalent(old, new.replace(b'    assert', b'    # noqa\n    assert'), ["test_profile"])


if __name__ == "__main__":
    unittest.main()
