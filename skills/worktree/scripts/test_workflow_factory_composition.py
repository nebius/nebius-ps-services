"""Real Git/process composition tests; adjacent lifecycle proofs are seam fixtures."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

import workflow_composition as composition
import workflow_execution as engine
import workflow_factory as factory
import workflow_validation as validation
import test_workflow_factory_epochs as epoch_fixture
from workflow_state import WorkflowError, digest, read, write
from test_workflow_execution import git


def composition_process_fixture(run_dir):
    """Retain real evaluators for composition-only synthetic lifecycle state."""
    real_process = validation.run_owned

    def fixture_process(*args, **options):
        # Workspace registration is a neighboring seam; the expected composition
        # checkout and all real process/control observations remain enforced.
        assert options["workspace_run"] == run_dir
        cwd = Path(options["cwd"])
        assert cwd.name == "checkout" and cwd.parent.parent == run_dir / "factory/compositions"
        return real_process(*args, **{**options, "workspace_run": None})

    return mock.patch.object(validation, "run_owned", side_effect=fixture_process)


class CompositionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.run = self.root / "run-test"
        self.repo = self.root / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "feature/factory")
        git(self.repo, "config", "user.name", "Factory Test")
        git(self.repo, "config", "user.email", "test@example.invalid")
        (self.repo / "README.md").write_text("fixture\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        self.binding = {"schema": "workflow/epoch-binding-v1", "epoch_sha256": "a" * 64}
        self.checks = {}
        self.counter = self.root / "checks.txt"
        for index, name in enumerate(("a", "b"), 1):
            execution = f"SLICE-{index:03}"
            candidate = self.root / execution
            branch = "candidate/" + name
            git(self.repo, "worktree", "add", "-b", branch, str(candidate), self.base)
            (candidate / (name + ".txt")).write_text(name)
            git(candidate, "add", "-A")
            git(candidate, "commit", "-qm", name)
            write(self.run / "execution" / execution / "coordinator.json", {
                "schema": engine.COORDINATOR_SCHEMA, "state_version": 1, "execution_id": execution,
                "status": "integrated", "final_evidence": "fixture-owned neighboring gates",
                "plan_digest": name * 64,
                "integration_worktree": str(candidate), "integration_branch": branch,
                "integration_head": git(candidate, "rev-parse", "HEAD"), "project_root": str(self.repo),
                "base_head": self.base, "base_branch": "feature/factory", "wave_ids": []})
            self.finalize(execution)
            self.checks[execution] = {"execution_id": execution, "plan_sha256": name * 64,
                "basis_sha256": name * 64, "check": {"id": "same-id", "argv": [sys.executable, "-B", "-c",
                    f"from pathlib import Path; assert Path('{name}.txt').read_text() == '{name}'; "
                    f"p=Path({str(self.counter)!r}); p.write_text((p.read_text() if p.exists() else '')+'{name}\\n')"],
                    "execution_policy": {"observation_interval_seconds": 1, "deadline": None}, "environment_keys": []}}
        for patch in (
            composition_process_fixture(self.run),
            mock.patch("workflow_objectives.authorize_coordinator", return_value=({"coordinator_session_sha256": "f" * 64}, {})),
            mock.patch("workflow_objectives.check_dispatch"),
            mock.patch.object(composition, "candidate_admission", side_effect=lambda _r, ex: {**self.binding, "execution_id": ex}),
            mock.patch("workflow_continuation.feature_ids", side_effect=lambda r, e: [e.replace("SLICE", "FEAT")]),
            mock.patch.object(composition, "binding", side_effect=lambda _r, ex: {**self.binding, "execution_id": ex}),
            mock.patch.object(composition, "execution_quiescent"),
            mock.patch.object(engine, "_load_coordinator", side_effect=lambda r, ex: read(r / "execution" / ex / "coordinator.json")),
            mock.patch.object(engine, "_require_resolved_failures"), mock.patch.object(engine, "_verify_execution_objective_impact"),
            mock.patch.object(composition, "_checks", side_effect=lambda _r, exs, **_: [self.checks[e] for e in exs]),
            mock.patch.object(composition, "_historical_checks", side_effect=lambda _r, intent: [
                self.checks[e] for e in [*sorted(intent["incorporated"]), intent["execution_id"]]]),
            mock.patch("workflow_capacity.resource_capacity", return_value=1),
            mock.patch("workflow_capacity._occupied_worktrees", return_value=set()),
            mock.patch("workflow_capacity.policy", return_value={"worker_worktree_limit": 32}),
            mock.patch("workflow_delivery.verify_completion", side_effect=lambda _r, value: value),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def finalize(self, execution):
        path = self.run / "execution" / execution / "coordinator.json"
        value = read(path)
        final = {"schema": "workflow/factory-finalization-v1", "execution_id": execution,
                 "head": value["integration_head"], "plan_sha256": value["plan_digest"],
                 "evidence": "Synthetic neighboring review", "issue_evidence": None}
        write(self.run / "factory/finalizations" / (digest(final) + ".json"), final)
        write(path, {**value, "factory_finalization": digest(final)})

    def charge(self, execution, failure, *, lifecycle="waves_completed", evidence=None):
        # Real classifier/diagnosis/count; neighboring run/native guards remain
        # explicit seam fixtures, as in the other tests in this module.
        from workflow_task_acceptance import _repair_owner
        rc = _repair_owner()
        from test_repair_control import failure_payload, validation_diagnosis
        candidate = read(self.run / "execution" / execution / "coordinator.json")
        payload = failure_payload(proposed="VALIDATION_DEFECT", lifecycle=lifecycle,
                                  commit=candidate["integration_head"])
        payload["execution_id"] = execution
        payload["fingerprints"]["plan"] = "sha256:" + candidate["plan_digest"]
        payload["evidence_digests"]["composition_failure"] = "sha256:" + (evidence or digest(failure))
        with mock.patch.object(rc, "_validate_worker_failure"), mock.patch.object(
                rc, "_failure_transition_lock", side_effect=lambda r, e, **_: rc._transition_lock(r, e)), mock.patch.object(
                rc, "_phase_state", side_effect=lambda r, e: read(r / "current-state.json")):
            event = rc.record_failure_event(self.run, payload)["event"]
            value = validation_diagnosis(event)
            value["execution_id"] = execution
            diagnosis = rc.record_diagnosis(self.run, value)["diagnosis"]
            classification = rc.classify_failure(self.run, execution, event["event_id"], diagnosis["diagnosis_id"])["classification"]
            write(self.run / "current-state.json", {"fingerprint_ids": [
                key + ":" + value for key, value in event["fingerprints"].items()]})
            return rc.begin_remediation(self.run, execution, classification["classification_id"], "localized",
                                        "Repair the exact aggregate observation", "evidence/composition.json")["attempt"]

    def test_counted_unchanged_candidate_retry_preserves_failed_attempt(self):
        execution = "SLICE-001"
        marker = self.root / "environment-ready"
        self.checks[execution]["check"]["argv"] = [sys.executable, "-B", "-c", f"from pathlib import Path; assert Path({str(marker)!r}).exists()"]
        composition.prepare(self.run, execution, expected_outer_head=self.base, session="owner")
        with self.assertRaises(WorkflowError):
            composition.validate(self.run, execution, session="owner")
        root, intent = composition._selected(self.run)
        old = (root / "attempt.json").read_bytes()
        failed = composition.failure(self.run, digest(intent))
        with self.assertRaises((WorkflowError, RuntimeError)):
            composition.retire(self.run, execution, reference=digest(intent), dispatch_id="0" * 64, session="owner")
        attempt = self.charge(execution, failed)
        retired = composition.retire(self.run, execution, reference=digest(intent), dispatch_id=attempt["dispatch_id"], session="owner")
        self.assertEqual(composition.retirement(self.run, digest(intent)), retired)
        self.assertEqual((root / "attempt.json").read_bytes(), old)
        # Another independent delivery must not erase A's charged recovery.
        other = self.compose("SLICE-002")
        self.promote_and_complete("SLICE-002", other)
        from workflow_task_acceptance import _repair_owner
        rc = _repair_owner()
        original_control = rc._load_control(self.run, execution)
        with mock.patch.object(rc, "_load_control", return_value={**original_control, "status": "diagnosis_required"}), \
                self.assertRaisesRegex(WorkflowError, "not active"):
            composition.prepare(self.run, execution, expected_outer_head=git(self.repo, "rev-parse", "HEAD"), session="owner")
        marker.write_text("ready")
        result = self.compose(execution)
        self.assertNotEqual(result["reference"], digest(intent))
        self.assertEqual(result["intent"]["recovery"]["retirement_sha256"], digest(retired))
        self.assertEqual((root / "attempt.json").read_bytes(), old)
        self.assertTrue((root / "checkout").is_dir())
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), other["receipt"]["head"])

    def test_resource_denial_prevents_composition_checkout_allocation(self):
        outer = git(self.repo, "rev-parse", "HEAD")
        with mock.patch("workflow_capacity.resource_capacity", return_value=0), self.assertRaisesRegex(WorkflowError, "headroom"):
            composition.prepare(self.run, "SLICE-001", expected_outer_head=outer, session="owner")
        root, _intent = composition._selected(self.run)
        self.assertFalse((root / "checkout").exists())
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), outer)

    def test_merge_conflict_is_retained_before_counted_retirement(self):
        (self.repo / "a.txt").write_text("conflicting aggregate")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "aggregate change")
        outer = git(self.repo, "rev-parse", "HEAD")
        with self.assertRaises(WorkflowError):
            composition.prepare(self.run, "SLICE-001", expected_outer_head=outer, session="owner")
        root, intent = composition._selected(self.run)
        self.assertFalse((root / "checkout").exists())
        self.assertEqual(read(root / "failure.json")["failure_code"], "COMPOSITION_CONFLICT")
        failed = composition.failure(self.run, digest(intent))
        attempt = self.charge("SLICE-001", failed)
        before = (root / "failure.json").read_bytes()
        composition.retire(self.run, "SLICE-001", reference=digest(intent), dispatch_id=attempt["dispatch_id"], session="owner")
        self.assertEqual((root / "failure.json").read_bytes(), before)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), outer)

    def pointer_cut(self, *, conflict):
        if conflict:
            (self.repo / "a.txt").write_text("conflict")
            git(self.repo, "add", "-A")
            git(self.repo, "commit", "-qm", "outer conflict")
        outer = git(self.repo, "rev-parse", "HEAD")
        writer = composition.write
        def interrupted(path, value, **kwargs):
            writer(path, value, **kwargs)
            if path.name == "aggregate-operation.json":
                raise RuntimeError("pointer-before-operation")
        with mock.patch.object(composition, "write", side_effect=interrupted), self.assertRaisesRegex(RuntimeError, "pointer"):
            composition.prepare(self.run, "SLICE-001", expected_outer_head=outer, session="owner")
        root, intent = composition._selected(self.run)
        self.assertFalse((root / "operation.json").exists())
        if conflict:
            with self.assertRaisesRegex(WorkflowError, "conflict retained"):
                composition.prepare(self.run, "SLICE-001", expected_outer_head=outer, session="owner")
            self.assertEqual(read(root / "operation.json")["status"], "failed")
        else:
            value = composition.prepare(self.run, "SLICE-001", expected_outer_head=outer, session="owner")
            self.assertEqual(value["status"], "prepared")
        self.assertEqual(composition._selected(self.run)[1], intent)

    def test_pointer_before_operation_replays_merge(self):
        self.pointer_cut(conflict=False)

    def test_pointer_before_operation_replays_conflict(self):
        self.pointer_cut(conflict=True)

    def test_intent_before_pointer_cut_preserves_single_writer_and_generation(self):
        writer = composition.write
        def interrupted(path, value, **kwargs):
            if path.name == "aggregate-operation.json":
                raise RuntimeError("intent-before-pointer")
            return writer(path, value, **kwargs)
        with mock.patch.object(composition, "write", side_effect=interrupted), self.assertRaisesRegex(RuntimeError, "intent"):
            composition.prepare(self.run, "SLICE-001", expected_outer_head=self.base, session="owner")
        paths = list((self.run / "factory/compositions").glob("*/intent.json"))
        self.assertEqual(len(paths), 1)
        before = paths[0].read_bytes()
        with self.assertRaisesRegex(WorkflowError, "retire the aggregate"):
            composition.require_candidate_mutable(self.run, "SLICE-001")
        composition.require_candidate_mutable(self.run, "SLICE-002")
        with self.assertRaisesRegex(WorkflowError, "another retained aggregate"):
            composition.prepare(self.run, "SLICE-002", expected_outer_head=self.base, session="owner")
        self.assertEqual(paths[0].read_bytes(), before)
        # Same exact owner resumes and completes; only then may B advance.
        result = self.compose("SLICE-001")
        self.promote_and_complete("SLICE-001", result)
        self.compose("SLICE-002")
        self.assertEqual(paths[0].read_bytes(), before)
        self.assertEqual(len(list((self.run / "factory/compositions").glob("*/intent.json"))), 2)

    def test_dirty_failed_check_is_retained_with_exact_observation(self):
        self.checks["SLICE-001"]["check"]["argv"] = [sys.executable, "-B", "-c",
            "from pathlib import Path; Path('a.txt').write_text('mutated'); Path('new.txt').write_text('new'); raise SystemExit(1)"]
        composition.prepare(self.run, "SLICE-001", expected_outer_head=self.base, session="owner")
        with self.assertRaises(WorkflowError):
            composition.validate(self.run, "SLICE-001", session="owner")
        root, intent = composition._selected(self.run)
        failed = composition.failure(self.run, digest(intent))
        attempt = self.charge("SLICE-001", failed)
        writer = composition.write
        def interrupted(path, value, **kwargs):
            if path.name == "operation.json" and value.get("status") == "retired":
                raise RuntimeError("after retirement proof")
            return writer(path, value, **kwargs)
        with mock.patch.object(composition, "write", side_effect=interrupted), self.assertRaisesRegex(RuntimeError, "retirement"):
            composition.retire(self.run, "SLICE-001", reference=digest(intent), dispatch_id=attempt["dispatch_id"], session="owner")
        value = composition.retire(self.run, "SLICE-001", reference=digest(intent), dispatch_id=attempt["dispatch_id"], session="owner")
        self.assertEqual(composition.retirement(self.run, digest(intent)), value)
        self.assertEqual((root / "checkout/a.txt").read_text(), "mutated")
        (root / "checkout/new.txt").write_text("changed after proof")
        with self.assertRaisesRegex(WorkflowError, "changed"):
            composition.retirement(self.run, digest(intent))

    def compose(self, execution):
        composition.prepare(self.run, execution, expected_outer_head=git(self.repo, "rev-parse", "HEAD"), session="owner")
        return composition.validate(self.run, execution, session="owner")

    def promote_and_complete(self, execution, value):
        coordinator = read(self.run / "execution" / execution / "coordinator.json")
        self.assertEqual(composition.promotion_target(self.run, execution, coordinator), value)
        git(self.repo, "merge", "--ff-only", value["receipt"]["head"])
        write(self.run / "execution" / execution / "coordinator.json", {**coordinator, "composition": value["reference"]})
        write(self.run / "delivery" / execution / "completion.json", {
            "execution_id": execution, "result_sha": value["receipt"]["head"]})
        composition.complete(self.run, execution)

    def test_two_original_candidates_compose_serially_with_all_fresh_checks(self):
        original = {ex: read(self.run / "execution" / ex / "coordinator.json")
                    for ex in ("SLICE-001", "SLICE-002")}
        first = self.compose("SLICE-001")
        with self.assertRaises(WorkflowError):
            composition.prepare(self.run, "SLICE-002", expected_outer_head=self.base, session="owner")
        self.promote_and_complete("SLICE-001", first)
        second = self.compose("SLICE-002")
        self.assertEqual(second["intent"]["outer_head"], first["receipt"]["head"])
        self.assertEqual(second["intent"]["candidate_base"], self.base)
        self.assertEqual(self.counter.read_text().splitlines(), ["a", "a", "b"])
        self.assertEqual([row["execution_id"] for row in second["receipt"]["outcomes"]], ["SLICE-001", "SLICE-002"])
        self.promote_and_complete("SLICE-002", second)
        self.assertEqual((self.repo / "a.txt").read_text(), "a")
        self.assertEqual((self.repo / "b.txt").read_text(), "b")
        for ex, old in original.items():
            current = read(self.run / "execution" / ex / "coordinator.json")
            self.assertEqual({k: v for k, v in current.items() if k != "composition"}, old)
        composition.complete(self.run, "SLICE-001")
        self.assertEqual(composition.proof(self.run, "SLICE-001", reference=first["reference"], historical=True), first)

    def test_failure_preserves_candidate_and_does_not_advance_outer(self):
        self.checks["SLICE-001"]["check"]["argv"] = [sys.executable, "-B", "-c", "raise SystemExit(7)"]
        composition.prepare(self.run, "SLICE-001", expected_outer_head=self.base, session="owner")
        with self.assertRaises(WorkflowError):
            composition.validate(self.run, "SLICE-001", session="owner")
        root, _ = composition._selected(self.run)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.base)
        self.assertTrue((root / "checkout/a.txt").is_file())
        self.assertEqual(read(root / "operation.json")["status"], "failed")
        self.assertEqual(read(root / "attempt.json")["outcomes"][0]["result"]["exit_code"], 7)
        with self.assertRaises(WorkflowError):
            composition.validate(self.run, "SLICE-001", session="owner")


    def test_same_parents_wrong_tree_denied_before_acceptance(self):
        original = engine.git
        def cut(repo, argv, label):
            if argv[0] == "merge":
                raise RuntimeError("before merge")
            return original(repo, argv, label)
        with mock.patch.object(engine, "git", side_effect=cut), self.assertRaisesRegex(RuntimeError, "merge"):
            composition.prepare(self.run, "SLICE-001", expected_outer_head=self.base, session="owner")
        root, intent = composition._selected(self.run)
        checkout = root / "checkout"
        (checkout / "unadmitted.txt").write_text("These bytes do not come from either parent")
        git(checkout, "add", "-A")
        tree = git(checkout, "write-tree")
        wrong = git(checkout, "commit-tree", tree, "-p", self.base, "-p", intent["candidate_head"], "-m", "wrong tree")
        # Fixture-owned disposable checkout only.
        git(checkout, "reset", "--hard", wrong)
        with self.assertRaises(WorkflowError):
            composition.prepare(self.run, "SLICE-001", expected_outer_head=self.base, session="owner")
        self.assertFalse(self.counter.exists())

    def test_head_move_and_receipt_tamper_deny_promotion(self):
        value = self.compose("SLICE-001")
        coordinator = read(self.run / "execution/SLICE-001/coordinator.json")
        (self.repo / "other.txt").write_text("other")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "outer advanced")
        with self.assertRaises(WorkflowError):
            composition.promotion_target(self.run, "SLICE-001", coordinator)
        root, _ = composition._selected(self.run)
        receipt = read(root / "attempt.json")
        write(root / "attempt.json", {**receipt, "tree": "0" * 40})
        with self.assertRaises(WorkflowError):
            composition.proof(self.run, "SLICE-001", reference=value["reference"], historical=True)
        self.assertNotEqual(digest(receipt), digest(read(root / "attempt.json")))

    def test_producer_before_status_crash_replays_without_repeating_checks(self):
        composition.prepare(self.run, "SLICE-001", expected_outer_head=self.base, session="owner")
        root, _ = composition._selected(self.run)
        writer = composition.write
        def interrupted(path, value, **kwargs):
            if path == root / "operation.json" and value.get("status") == "verified":
                raise RuntimeError("crash after producer index")
            return writer(path, value, **kwargs)
        with mock.patch.object(composition, "write", side_effect=interrupted), self.assertRaises(RuntimeError):
            composition.validate(self.run, "SLICE-001", session="owner")
        self.assertEqual(read(root / "operation.json")["status"], "validating")
        value = composition.validate(self.run, "SLICE-001", session="owner")
        self.assertEqual(self.counter.read_text().splitlines(), ["a"])
        self.promote_and_complete("SLICE-001", value)

    def test_cleanup_before_completion_record_crash_replays_without_new_git_effects(self):
        value = self.compose("SLICE-001")
        root, _ = composition._selected(self.run)
        writer = composition.write
        def interrupted(path, value, **kwargs):
            if path == root / "operation.json" and value.get("status") == "complete":
                raise RuntimeError("crash after cleanup")
            return writer(path, value, **kwargs)
        with mock.patch.object(composition, "write", side_effect=interrupted), self.assertRaises(RuntimeError):
            self.promote_and_complete("SLICE-001", value)
        self.assertFalse((root / "checkout").exists())
        composition.complete(self.run, "SLICE-001")
        self.assertEqual(read(root / "operation.json")["status"], "complete")



class _AdmissionFrontier(Exception):
    """Stop before coordinator/candidate access after the real admission owner."""


class CompositionAdmissionTests(unittest.TestCase):
    queue = epoch_fixture.FactoryEpochTests.queue

    def setUp(self):
        # Epoch, activation, binding history, pending publication and project
        # locking are real. Authority/input observations are explicit fixtures.
        epoch_fixture.FactoryEpochTests.setUp(self)
        self.activate()
        self.bound = factory.bind(self.run, "SLICE-001")
        factory.inputs.reset_mock()
        self.frontier = _AdmissionFrontier("admission complete; no composition effect")
        self.enterContext(mock.patch("workflow_objectives.check_dispatch"))
        self.loaded = self.enterContext(mock.patch.object(engine, "_load_coordinator", side_effect=self.frontier))

    def records(self):
        return {path.relative_to(self.run): path.read_bytes() for path in self.run.rglob("*.json")}

    def prepare(self):
        return composition.prepare(self.run, "SLICE-001", expected_outer_head="a" * 40, session="test-owner")

    def admitted(self):
        before = self.records()
        with self.assertRaises(_AdmissionFrontier) as caught:
            self.prepare()
        self.assertIs(caught.exception, self.frontier)
        self.assertEqual(self.records(), before)
        self.assertFalse((self.run / "factory/compositions").exists())

    def denied(self, operation=None):
        before = self.records()
        self.loaded.reset_mock()
        with self.assertRaises((WorkflowError, OSError)) as caught:
            (operation or self.prepare)()
        self.loaded.assert_not_called()
        self.assertEqual(self.records(), before)
        self.assertFalse((self.run / "factory/compositions").exists())
        error = caught.exception
        return type(error), getattr(error, "code", None), str(error)

    def original_pair(self):
        from workflow_state import lock
        with lock(self.run.parent):
            factory.admission(self.run)
            return factory.binding(self.run, "SLICE-001")

    def test_prepare_reads_inputs_once_versus_original_pair_twice(self):
        self.assertEqual(self.original_pair(), self.bound)
        self.assertEqual(factory.inputs.call_count, 2)
        factory.inputs.reset_mock()
        self.admitted()
        self.assertEqual(factory.inputs.call_count, 1)
        self.admitted()
        self.assertEqual(factory.inputs.call_count, 2)

    def test_current_inputs_rechecked_between_calls_and_after_binding_read(self):
        original = self.observed
        for field, changed in (("objective_sha256", "d" * 64), ("inputs", {"changed": True}),
                               ("pair", {"requirements": "e" * 64, "design": "f" * 64})):
            with self.subTest(field=field):
                self.observed = {**original, field: changed}
                self.denied()
                self.observed = original
                self.admitted()
        reader = factory.read
        binding_path = self.run / "factory/binding-history" / (digest(self.bound) + ".json")
        entered = []

        def drift(path, *args, **kwargs):
            value = reader(path, *args, **kwargs)
            if path == binding_path and not entered:
                entered.append(True)
                self.observed = {**original, "objective_sha256": "d" * 64}
            return value

        with mock.patch.object(factory, "read", side_effect=drift):
            self.denied()
        self.assertEqual(entered, [True])
        self.observed = original
        self.admitted()

    def test_pending_and_inactive_factory_stop_before_inputs_or_body(self):
        activation = self.run / "factory/activation.json"
        raw, mode = activation.read_bytes(), activation.stat().st_mode & 0o777
        activation.unlink()
        try:
            self.denied()
            factory.inputs.assert_not_called()
        finally:
            activation.write_bytes(raw)
            activation.chmod(mode)
        self.queue()
        factory.inputs.reset_mock()
        self.denied()
        factory.inputs.assert_not_called()
        self.assertEqual(factory.binding(self.run, "SLICE-001"), self.bound)

    def test_combined_input_and_binding_errors_preserve_original_precedence(self):
        path = self.run / "factory/bindings/SLICE-001.json"
        raw, mode = path.read_bytes(), path.stat().st_mode & 0o777
        original = self.observed
        for changed_inputs in (False, True):
            self.observed = {**original, "objective_sha256": "d" * 64} if changed_inputs else original
            for replacement in (None, b'{"unexpected": true}', b'{'):
                with self.subTest(changed_inputs=changed_inputs, replacement=replacement):
                    if replacement is None:
                        path.unlink()
                    else:
                        path.write_bytes(replacement)
                    try:
                        self.assertEqual(self.denied(self.original_pair), self.denied())
                    finally:
                        path.write_bytes(raw)
                        path.chmod(mode)
        self.observed = original
        self.admitted()

    def test_tampered_epoch_binding_and_obsolete_binding_deny_before_body(self):
        paths = [self.run / "factory/activation.json", self.run / "factory/epoch.json",
                 self.run / "factory/epochs" / (self.bound["epoch_sha256"] + ".json"),
                 self.run / "factory/bindings/SLICE-001.json",
                 self.run / "factory/binding-history" / (digest(self.bound) + ".json")]
        for path in paths:
            with self.subTest(path=path.parent.name):
                raw = path.read_bytes()
                write(path, {**read(path), "unexpected": True})
                try:
                    self.denied()
                finally:
                    path.write_bytes(raw)
                self.admitted()
        self.queue()
        self.observed = {**self.observed, "objective_sha256": "d" * 64}
        factory.advance(self.run, expected_epoch=self.bound["epoch_sha256"], session="test-owner")
        self.denied()
        self.assertEqual(factory.binding(self.run, "SLICE-001", current=False), self.bound)

    def test_existing_helper_unexpected_errors_and_cancellation_propagate(self):
        for error in (RuntimeError("unexpected fixture error"), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__):
                factory.inputs.reset_mock()
                with mock.patch.object(factory, "binding", side_effect=error), self.assertRaises(type(error)) as caught:
                    self.prepare()
                self.assertIs(caught.exception, error)
                factory.inputs.assert_not_called()
                self.loaded.assert_not_called()

if __name__ == "__main__":
    unittest.main()
