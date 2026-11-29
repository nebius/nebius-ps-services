"""Late TDD recovery against real Git; native termination uses explicit fixtures."""

import hashlib
import importlib
import unittest
from unittest import mock

import workflow_execution as engine
from workflow_publication import _basis
from workflow_state import WorkflowError, read, write
from test_workflow_design_revision import RevisionFixture, git, fixture_replan_future


class TestRevisionTests(RevisionFixture):
    def classify(self, coordinator):
        from test_repair_control import failure_payload
        payload = failure_payload(proposed="TEST_DEFECT", commit=self.tdd, lifecycle="active_task")
        payload["phase"] = "sdlc-implement-plan"
        payload["fingerprints"] = {
            **{key: "sha256:" + value for key, value in self.before.items()},
            "plan": "sha256:" + coordinator["plan_digest"], "basis": "sha256:" + self.old_basis,
        }
        event = self.repair.record_failure_event(self.run_dir, payload)["event"]
        self.classification = self.repair.classify_failure(
            self.run_dir, "FEAT-001", event["event_id"])["classification"]
        self.assertEqual(self.classification["corrective_mode"], "test_revision")
        self.assertEqual(self.classification["next_recommended_skill"], "sdlc-tdd")
        self.assertTrue({"plan", "execution_preparation", "implementation", "validation", "tests"}
                        <= set(self.classification["invalidates"]))
        self.dispatch = self.repair.begin_remediation(
            self.run_dir, "FEAT-001", self.classification["classification_id"], "localized",
            "Correct the proven test fixture without changing accepted behavior.",
            "evidence/test-fixture-cause.json")["attempt"]

    def prepare_revision(self, files=None):
        owner = importlib.import_module("workflow_revision")
        return owner.prepare_test_revision(
            self.run_dir, "FEAT-001", self.classification["classification_id"],
            self.dispatch["dispatch_id"], [self.termination], files or ["tests/contract.txt"], self.session)

    def review(self, prepared):
        path = self.integration / "tests/contract.txt"
        path.write_text("corrected test-only fixture; accepted behavior unchanged\n")
        self.review_path = self.run_dir / "evidence/test-review.json"
        write(self.review_path, {
            "schema": "workflow/test-revision-review-v1", "prepare_sha256": prepared["sha256"],
            "files": {"tests/contract.txt": {"before": prepared["test_files"]["tests/contract.txt"],
                      "after": {"mode": "100644", "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}}},
            "criteria_unchanged": True, "reason": "Only fixture setup is corrected; assertions retain the accepted contract.",
        })

    def seal(self):
        return importlib.import_module("workflow_revision").seal_test_revision(
            self.run_dir, "FEAT-001", self.dispatch["dispatch_id"], self.review_path,
            "test: repair the classified fixture", self.session)

    def test_late_test_revision_preserves_failure_and_dispatches_fresh_assignment(self):
        with self.assertRaises(engine.ExecutionError):
            engine.seal_tdd_base(self.run_dir, "FEAT-001", "cannot reopen original seal")
        prepared = self.prepare_revision()
        self.review(prepared)
        sealed = self.seal()
        self.assertEqual(self.seal(), sealed)
        self.assertEqual(git(self.integration, "rev-parse", "HEAD^"), self.tdd)
        self.assertEqual(git(self.integration, "diff-tree", "--no-commit-id", "--name-only", "-r", sealed["head"]), "tests/contract.txt")
        self.assertEqual(self.spec_digests(), self.before)
        self.assertEqual(self.candidate.read_bytes(), self.candidate_bytes)
        self.assertEqual(read(engine.assignment_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")), self.original_assignment)
        original = self.fixture.plan.read_text()
        replacement = self.fixture.plan.with_name("FEAT-001.plan.v2.md")
        replacement.write_text(original.replace("Plan v1", "Plan v2") + "### TASK-002" + original.split("### TASK-001", 1)[1])
        replacement.with_suffix(".md.lock").write_text("locked\n")
        fixture_replan_future(self.run_dir, "FEAT-001", replacement, 1)
        fresh = engine.prepare_wave(self.run_dir, "FEAT-001", "WAVE-002")[0]
        self.assertEqual(fresh["base_head"], sealed["head"])
        self.assertNotEqual(_basis(self.run_dir, "FEAT-001"), self.old_basis)
        self.assertNotEqual(fresh["assignment_digest"], self.assignment["assignment_digest"])

    def test_preparation_rejects_protected_paths_and_wrong_authority(self):
        owner = importlib.import_module("workflow_revision")
        original = read(engine.coordinator_path(self.run_dir, "FEAT-001"))
        for files in (["docs/design.md"], ["docs/requirements.md"], ["../tests/contract.txt"],
                      ["/tests/contract.txt"], ["tests/contract.txt", "tests/contract.txt"], ["tests"]):
            with self.subTest(files=files), self.assertRaises(engine.ExecutionError):
                self.prepare_revision(files)
        with self.assertRaises(engine.ExecutionError):
            owner.prepare_design_revision(self.run_dir, "FEAT-001", self.classification["classification_id"],
                                          self.dispatch["dispatch_id"], [self.termination], self.session)
        self.assertEqual(read(engine.coordinator_path(self.run_dir, "FEAT-001")), original)

    def test_missing_selected_file_is_a_structured_rejection(self):
        with self.assertRaises(engine.ExecutionError):
            self.prepare_revision(["tests/missing.py"])

    def test_preparation_requires_exact_termination_no_partial_merge_and_released_lease(self):
        import workflow_resources as resources
        owner = importlib.import_module("workflow_revision")
        with self.assertRaises(engine.ExecutionError):
            owner.prepare_test_revision(self.run_dir, "FEAT-001", self.classification["classification_id"],
                                        self.dispatch["dispatch_id"], [], ["tests/contract.txt"], self.session)
        path = engine.wave_path(self.run_dir, "FEAT-001", "WAVE-001")
        original = read(path)
        write(path, {**original, "integrated_task_ids": ["TASK-001"]})
        with self.assertRaises(engine.ExecutionError):
            self.prepare_revision()
        write(path, original)
        assignment_path = engine.assignment_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        resources.acquire(self.run_dir.parents[2], assignment_path, "design-test", self.worker_session)
        with self.assertRaises(engine.ExecutionError):
            self.prepare_revision()
        self.assertEqual(read(path), original)
        resources.release(self.run_dir.parents[2], assignment_path, "design-test", self.session,
                          termination=self.termination)
        self.prepare_revision()

    def test_frozen_acceptance_harness_is_never_a_repair_file(self):
        owner = importlib.import_module("workflow_revision")
        original_read = owner.read
        policy = {"tasks": {"TASK-001": {"criteria": [{"check": {
            "harness": {"tests/contract.txt": "a" * 64}}}]}}}
        def frozen_basis(path):
            value = original_read(path)
            if path.parent == self.run_dir / "bases/FEAT-001":
                return {**value, "task_acceptance_policy": policy,
                        "task_acceptance_policy_sha256": engine.canonical_digest(policy)}
            return value
        with mock.patch.object(owner, "read", side_effect=frozen_basis), self.assertRaisesRegex(
                engine.ExecutionError, "protected"):
            owner._test_files(self.run_dir, "FEAT-001", engine._load_coordinator(self.run_dir, "FEAT-001"),
                              ["tests/contract.txt"])

    def test_changed_review_bytes_criteria_and_symlinks_are_rejected_before_staging(self):
        prepared = self.prepare_revision()
        self.review(prepared)
        original = read(self.review_path)
        index = git(self.integration, "write-tree")
        for changes in ({"criteria_unchanged": False}, {"prepare_sha256": "0" * 64}, {"reason": ""}):
            write(self.review_path, {**original, **changes})
            with self.assertRaises(engine.ExecutionError):
                self.seal()
            self.assertEqual(git(self.integration, "write-tree"), index)
        write(self.review_path, original)
        path = self.integration / "tests/contract.txt"
        path.write_text("unreviewed change\n")
        with self.assertRaises(engine.ExecutionError):
            self.seal()
        path.unlink()
        path.symlink_to("../README.md")
        with self.assertRaises(engine.ExecutionError):
            self.seal()
        self.assertEqual(git(self.integration, "rev-parse", "HEAD"), self.tdd)

    def test_unrelated_staged_content_and_canonical_drift_are_preserved(self):
        prepared = self.prepare_revision()
        self.review(prepared)
        path = self.integration / "README.md"
        original = path.read_bytes()
        path.write_text("unrelated staged change\n")
        git(self.integration, "add", "-A")
        path.write_bytes(original)
        index = git(self.integration, "write-tree")
        with self.assertRaises(engine.ExecutionError):
            self.seal()
        self.assertEqual(git(self.integration, "write-tree"), index)
        git(self.integration, "restore", "--staged", "README.md")
        design = self.integration / "docs/design.md"
        design.write_bytes(design.read_bytes() + b"\nUnpublished canonical change.\n")
        with self.assertRaises(engine.ExecutionError):
            self.seal()
        self.assertEqual(git(self.integration, "rev-parse", "HEAD"), self.tdd)

    def test_pending_replay_retains_failure_and_blocks_replan(self):
        owner = importlib.import_module("workflow_revision")
        prepared = self.prepare_revision()
        self.assertEqual(self.prepare_revision(), prepared)
        self.assertEqual(owner.observe_pending_revision(self.run_dir, "FEAT-001"), prepared)
        with self.assertRaises(engine.ExecutionError):
            self.prepare_revision(["README.md"])
        with self.assertRaises(engine.ExecutionError):
            fixture_replan_future(self.run_dir, "FEAT-001", self.fixture.plan, 1)
        self.assertEqual(self.candidate.read_bytes(), self.candidate_bytes)
        (self.integration / "unrelated.txt").write_text("unrelated pending change\n")
        with self.assertRaises(engine.ExecutionError):
            owner.observe_pending_revision(self.run_dir, "FEAT-001")

    def test_interrupted_commit_resumes_without_second_commit(self):
        owner = importlib.import_module("workflow_revision")
        prepared = self.prepare_revision()
        self.review(prepared)
        save = owner._save
        def interrupted(path, value):
            if path.name == "sealed.json":
                raise RuntimeError("synthetic interruption after commit")
            return save(path, value)
        with mock.patch.object(owner, "_save", side_effect=interrupted), self.assertRaises(RuntimeError):
            self.seal()
        committed = git(self.integration, "rev-parse", "HEAD")
        self.assertNotEqual(committed, self.tdd)
        self.assertEqual(self.seal()["head"], committed)
        self.assertEqual(self.seal()["head"], committed)
        self.assertEqual(git(self.integration, "rev-list", "--count", self.tdd + "..HEAD"), "1")

    def test_stale_dispatch_cannot_prepare_or_seal(self):
        control_path = self.repair._control_path(self.run_dir, "FEAT-001")
        original = read(control_path)
        write(control_path, {**original, "status": "blocked_missing_evidence"})
        with self.assertRaises(engine.ExecutionError):
            self.prepare_revision()
        write(control_path, original)
        prepared = self.prepare_revision()
        self.review(prepared)
        write(control_path, {**original, "status": "blocked_missing_evidence"})
        with self.assertRaises(engine.ExecutionError):
            self.seal()
        self.assertEqual(git(self.integration, "rev-parse", "HEAD"), self.tdd)


class ConcurrentTestRevisionFixture(RevisionFixture):
    """Real isolated Git candidates; worker identities are deterministic fixtures."""

    second_target = False
    admit_second = False
    review = TestRevisionTests.review
    seal = TestRevisionTests.seal

    classify = TestRevisionTests.classify

    def prepare_revision(self, files=None):
        import workflow_revision as revision
        return revision.prepare_test_revision(self.run_dir, "FEAT-001",
            self.classification["classification_id"], self.dispatch["dispatch_id"],
            [self.termination, *([self.second_termination] if self.admit_second else [])],
            files or ["tests/contract.txt"], self.session)

    def configure_plan(self):
        super().configure_plan()
        if self.second_target:
            text = self.fixture.plan.read_text()
            self.fixture.plan.write_text(text + "### TASK-002" + text.split("### TASK-001", 1)[1]
                .replace("src/a.py", "src/b.py").replace("code:a", "code:b")
                .replace("runtime:design-test", "runtime:second-test"))
        if self.admit_second:
            original_ingest = self.fixture.result_ingest
            def ingest(assignment, status="implemented", **kwargs):
                if status == "blocked" and assignment["task_id"] == "TASK-001":
                    from workflow_task_acceptance import produce
                    path = engine.assignment_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-002")
                    sibling = read(path)
                    _, native = self.fixture.result_start(sibling)
                    self.fixture.result_write(sibling)
                    self.assertEqual(produce(path, native)["outcome"], "passed")
                    receipt, self.second_termination, _ = original_ingest(sibling)
                    self.fixture.result_finish(sibling, receipt, self.second_termination)
                    engine.admit_task(self.run_dir, "FEAT-001", "WAVE-001", "TASK-002", self.second_termination)
                return original_ingest(assignment, status, **kwargs)
            self.fixture.result_ingest = ingest
        from workflow_factory import activate
        from workflow_capacity import policy, digest
        run = read(self.run_dir / "run.json")
        write(self.run_dir / "current-state.json", {
            "state_version": 2, "run_id": self.run_dir.name, "project_id": run["project_id"],
            "current_execution": None, "checkpoint_id": "checkpoint-0001",
            "current_phase": "sdlc-auto-steering", "status": "running", "needs_human": False})
        activate(self.run_dir, expected_policy=digest(policy(self.run_dir, worker_limit=2, initialize=True)), session=self.session)

    def peer(self, claim="src/peer.py", *, start=True):
        from pathlib import Path
        from test_workflow_fixture import prepare_execution
        plan = self.run_dir / "plans/FEAT-002.plan.v1.md"
        plan.write_text(self.fixture.plan.read_text().split("### TASK-002")[0].replace("FEAT-001", "FEAT-002")
                        .replace("src/a.py", claim).replace("code:a", "code:peer")
                        .replace("runtime:design-test", "runtime:peer-test"))
        plan.with_suffix(".md.lock").write_text("locked\n")
        coordinator = prepare_execution(self.run_dir, self.project, "FEAT-002", plan, 2,
                                        session=self.session)
        engine.seal_tdd_base(self.run_dir, "FEAT-002", "test: independent peer baseline")
        assignment = engine.prepare_wave(self.run_dir, "FEAT-002", "WAVE-001")[0]
        self.peer_assignment, self.peer_session = assignment, "independent-peer-worker"
        self.peer_checkout = Path(assignment["worktree"])
        if start:
            self.start_peer()
        return coordinator

    def start_peer(self):
        from pathlib import Path
        from workflow_objectives import session_hash
        args = (self.run_dir, "FEAT-002", "WAVE-001", "TASK-001", self.peer_assignment["assignment_digest"])
        engine.arm_task(*args, next_session_sha256=session_hash(self.peer_session))
        engine.start_task(*args, self.peer_session, Path(self.peer_assignment["scope_cwd"]))
        (self.peer_checkout / "src").mkdir(exist_ok=True)
        (self.peer_checkout / "src/peer.py").write_text("PEER = 'retained active bytes'\n")

    def shared_capacity(self):
        """Explicit synthetic registry; all lifecycle mutations use its real owner."""
        import workflow_projects as projects
        run = read(self.run_dir / "run.json")
        projects.reserve(self.run_dir, run, self.run_dir.parents[2], run["coordinator_session_sha256"])
        projects.update(self.run_dir, expected="requested", state="admitted")
        projects.update(self.run_dir, expected="admitted", state="allocated")
        write(self.run_dir / "run.json", {**run, "shared_admission": True})
        self.registry = self.run_dir.parents[2] / "workflow-capacity/reservations.json"
        assignments = [read(path) for path in (self.run_dir / "execution").glob("*/assignments/*/*.json")]
        keys = ["/".join(assignment[name] for name in ("execution_id", "wave_id", "task_id"))
                for assignment in assignments]
        workers = [key for key in keys if read(engine.task_path(self.run_dir, *key.split("/")))["status"] != "finished"]
        write(self.registry, {"schema": projects.CAPACITY_SCHEMA, "next_sequence": 2,
            "runs": {str(self.run_dir): {"sequence": 1, "admitted": True, "workers": workers,
                "worktrees": keys, "last_wave": 0, "waiting_waves": [], "native_ceiling": 2,
                "active_waves": sorted({key.rsplit("/", 1)[0] for key in workers})}}})

    def peer_reservations(self):
        row = read(self.registry)["runs"][str(self.run_dir)]
        return {name: [key for key in row[name] if key.startswith("FEAT-002/")]
                for name in ("workers", "worktrees", "active_waves", "waiting_waves")}


class ConcurrentTestRevisionTests(ConcurrentTestRevisionFixture):

    def test_active_peer_survives_prepare_observe_seal_and_replay(self):
        from pathlib import Path
        import workflow_revision as revision
        import workflow_resources as resources
        self.peer()
        self.shared_capacity()
        reservations = self.peer_reservations()
        assignment_path = engine.assignment_path(self.run_dir, "FEAT-002", "WAVE-001", "TASK-001")
        lease = resources.acquire(self.run_dir.parents[2], assignment_path, "peer-test", self.peer_session)
        paths = list((self.run_dir / "execution/FEAT-002").rglob("*.json"))
        paths += list((self.run_dir / "resource-reservations").glob("FEAT-002-*.json"))
        paths += [Path(lease["lease_path"]), self.peer_checkout / "src/peer.py"]
        before = {path: path.read_bytes() for path in paths}
        prepared = self.prepare_revision()
        self.assertEqual(self.prepare_revision(), prepared)
        self.assertEqual(revision.observe_pending_revision(self.run_dir, "FEAT-001"), prepared)
        self.review(prepared)
        sealed = self.seal()
        self.assertEqual(self.seal(), sealed)
        self.assertEqual({path: path.read_bytes() for path in paths}, before)
        self.assertEqual(self.peer_reservations(), reservations)
        engine._assert_current_assignment(self.run_dir, "FEAT-002",
            engine._load_coordinator(self.run_dir, "FEAT-002"), self.peer_assignment)
        engine.heartbeat_task(self.run_dir, "FEAT-002", "WAVE-001", "TASK-001",
            self.peer_assignment["assignment_digest"], "implementing", self.peer_session,
            Path(self.peer_assignment["scope_cwd"]))

    def test_crash_after_superseding_before_capacity_release_and_commit_replays(self):
        import workflow_projects as projects
        import workflow_revision as revision
        import workflow_task_claims as claims
        self.peer()
        self.shared_capacity()
        reservations = self.peer_reservations()
        with mock.patch.object(projects, "release_resources", side_effect=RuntimeError("capacity cut")), \
                self.assertRaisesRegex(RuntimeError, "capacity cut"):
            self.prepare_revision()
        prepared = read(revision._directory(self.run_dir, "FEAT-001", self.dispatch["dispatch_id"], "test") / "prepare.json")
        with self.assertRaises(WorkflowError):
            claims.inventory(self.run_dir)
        for change in ({"execution_id": "FEAT-002"}, {"sha256": "0" * 64}):
            with self.subTest(change=change), self.assertRaises((WorkflowError, engine.ExecutionError)):
                claims.inventory(self.run_dir, retiring_revision={**prepared, **change})
        self.assertEqual(self.prepare_revision(), prepared)
        self.review(prepared)
        save = revision._save
        def cut(path, value):
            if path.name == "sealed.json":
                raise RuntimeError("commit cut")
            return save(path, value)
        with mock.patch.object(revision, "_save", side_effect=cut), self.assertRaisesRegex(RuntimeError, "commit cut"):
            self.seal()
        committed = engine.head(self.integration)
        self.assertEqual(self.seal()["head"], committed)
        self.assertEqual(self.seal()["head"], committed)
        self.assertEqual(self.peer_reservations(), reservations)
        self.assertEqual(git(self.integration, "rev-list", "--count", self.tdd + "..HEAD"), "1")

    def test_peer_test_file_overlap_rejects_before_retirement(self):
        self.peer("tests/contract.txt")
        wave = engine.wave_path(self.run_dir, "FEAT-001", "WAVE-001")
        original = wave.read_bytes()
        with self.assertRaisesRegex(engine.ExecutionError, "conflicts"):
            self.prepare_revision()
        self.assertEqual(wave.read_bytes(), original)

    def test_distinct_checkout_paths_cannot_share_a_branch_ref(self):
        from pathlib import Path
        self.peer()
        path = engine.coordinator_path(self.run_dir, "FEAT-002")
        coordinator = read(path)
        target = engine._load_coordinator(self.run_dir, "FEAT-001")
        checkout = Path(coordinator["integration_worktree"])
        # Simulate Git's forceable same-ref condition without changing product bytes.
        git(checkout, "symbolic-ref", "HEAD", "refs/heads/" + target["integration_branch"])
        write(path, {**coordinator, "integration_branch": target["integration_branch"],
                     "integration_head": engine.head(checkout)})
        with self.assertRaisesRegex(engine.ExecutionError, "checkout ownership"):
            self.prepare_revision()

    def test_retirement_exclusion_requires_superseded_wave_and_helper_adoption_stays_global(self):
        import workflow_revision as revision
        import workflow_task_claims as claims
        self.peer()
        coordinator = engine._load_coordinator(self.run_dir, "FEAT-001")
        with self.assertRaisesRegex(WorkflowError, "outstanding workers"):
            revision._revision_quiescence(self.run_dir, "FEAT-001", coordinator, "test", "WAVE-001",
                                          ["tests/contract.txt"], adoption={"review": "helper"})
        with mock.patch.object(revision, "_reconcile", side_effect=RuntimeError("before superseding")), \
                self.assertRaisesRegex(RuntimeError, "before superseding"):
            self.prepare_revision()
        prepared = read(revision._directory(self.run_dir, "FEAT-001", self.dispatch["dispatch_id"], "test") / "prepare.json")
        before = claims.inventory(self.run_dir)
        during = claims.inventory(self.run_dir, retiring_revision=prepared)
        self.assertEqual(during, before, "prepare proof must retain every claim before superseding")
        self.prepare_revision()

    def test_target_writers_leases_and_interrupted_evaluators_still_block(self):
        import workflow_resources as resources
        self.peer()
        original = read(self.termination)
        write(self.termination, {**original, "status": "running"})
        with self.assertRaisesRegex(engine.ExecutionError, "termination"):
            self.prepare_revision()
        write(self.termination, original)
        assignment_path = engine.assignment_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        resources.acquire(self.run_dir.parents[2], assignment_path, "design-test", self.worker_session)
        with self.assertRaisesRegex(engine.ExecutionError, "leases"):
            self.prepare_revision()
        resources.release(self.run_dir.parents[2], assignment_path, "design-test", self.session,
                          termination=self.termination)
        operation = self.run_dir / "execution/FEAT-001/validation/operations/interrupted.json"
        write(operation, {"status": "interrupted", "target": {"execution_id": "FEAT-001"}})
        with self.assertRaisesRegex(engine.ExecutionError, "not quiescent"):
            self.prepare_revision()
        write(operation, {**read(operation), "termination_proven": True})
        self.prepare_revision()

    def test_peer_evaluator_is_allowed_but_shared_or_ambiguous_targets_block(self):
        import workflow_revision as revision
        self.peer()
        operation = self.run_dir / "task-acceptance/operations/peer.json"
        identity = {key: self.peer_assignment[key] for key in
                    ("execution_id", "wave_id", "task_id", "assignment_digest", "basis_sha256")}
        write(operation, {"status": "running", "target": identity})
        prepared = self.prepare_revision()
        self.assertEqual(revision.observe_pending_revision(self.run_dir, "FEAT-001"), prepared)
        self.review(prepared)
        for target in ({}, {**identity, "assignment_digest": "0" * 64},
                       {**identity, "execution_id": "FEAT-001"}):
            write(operation, {"status": "running", "target": target})
            with self.subTest(target=target), self.assertRaises((engine.ExecutionError, WorkflowError)):
                revision.observe_pending_revision(self.run_dir, "FEAT-001")
            with self.assertRaises(engine.ExecutionError):
                self.seal()
        write(operation, {"status": "running", "target": identity})
        shared = self.run_dir / "aggregation/operations/shared.json"
        write(shared, {"status": "running", "target": identity})
        with self.assertRaisesRegex(engine.ExecutionError, "shared or ambiguous"):
            self.seal()
        write(shared, {**read(shared), "status": "verified"})
        self.seal()

    def test_shared_helper_spec_epoch_and_plan_drift_fail_closed(self):
        import workflow_revision as revision
        import workflow_impact as impact
        self.peer()
        prepared = self.prepare_revision()
        self.review(prepared)
        coordinator = engine._load_coordinator(self.run_dir, "FEAT-001")
        basis = read(self.run_dir / "bases/FEAT-001" / (self.old_basis + ".json"))
        changed = {**basis["identities"], str(revision.__file__): "f" * 64}
        with mock.patch.object(impact, "_identity_files", return_value=changed):
            with self.assertRaises(engine.ExecutionError):
                self.prepare_revision()
            with self.assertRaises(engine.ExecutionError):
                revision.observe_pending_revision(self.run_dir, "FEAT-001")
            with self.assertRaises(engine.ExecutionError):
                self.seal()
        for path in (self.project / "docs/design.md", self.fixture.plan,
                     self.run_dir / "factory/epoch.json"):
            before = path.read_bytes()
            try:
                if path.suffix == ".json":
                    write(path, {"sha256": "0" * 64})
                else:
                    path.write_bytes(before + b"\nDrifted shared input\n")
                with self.subTest(path=path.name), self.assertRaises((engine.ExecutionError, WorkflowError, FileNotFoundError)):
                    self.seal()
            finally:
                path.write_bytes(before)
        self.assertEqual(engine._load_coordinator(self.run_dir, "FEAT-001"), coordinator)
        self.seal()


class MixedTargetRevisionTests(ConcurrentTestRevisionFixture):
    second_target = True
    admit_second = True

    def test_admitted_task_projection_crash_replays_without_releasing_peer(self):
        import workflow_revision as revision
        self.peer()
        self.shared_capacity()
        peer = self.peer_reservations()
        originals = {path: path.read_bytes() for folder in ("admissions", "results", "assignments", "terminations")
                     for path in (self.run_dir / "execution/FEAT-001" / folder).rglob("*.json")}
        target = engine.task_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-002")
        original_write = revision.write
        def cut(path, value, **kwargs):
            result = original_write(path, value, **kwargs)
            if path == target and value.get("status") == "superseded":
                raise RuntimeError("admitted projection cut")
            return result
        with mock.patch.object(revision, "write", side_effect=cut), self.assertRaisesRegex(RuntimeError, "projection cut"):
            self.prepare_revision()
        self.assertEqual(read(engine.wave_path(self.run_dir, "FEAT-001", "WAVE-001"))["status"], "running")
        prepared = self.prepare_revision()
        self.review(prepared)
        self.seal()
        self.assertEqual(self.peer_reservations(), peer)
        self.assertEqual({path: path.read_bytes() for path in originals}, originals)


class ReservedTargetRevisionTests(ConcurrentTestRevisionFixture):
    second_target = True

    def test_unallocated_target_reservation_is_not_retired(self):
        self.shared_capacity()
        # Explicitly model a reservation/assignment publication cut. No native
        # worker was started for this second allocation.
        assignment = engine.assignment_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-002")
        assignment.unlink()
        path = engine.task_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-002")
        state = read(path)
        write(path, {**state, "status": "planned", "assignment_digest": None})
        wave_path = engine.wave_path(self.run_dir, "FEAT-001", "WAVE-001")
        wave = read(wave_path)
        write(wave_path, {**wave, "active_task_ids": ["TASK-001"], "ready_task_ids": ["TASK-002"]})
        before = {path: path.read_bytes() for path in (self.registry, wave_path)}
        with self.assertRaisesRegex(engine.ExecutionError, "unallocated target writer reservation"):
            self.prepare_revision()
        self.assertEqual({path: path.read_bytes() for path in before}, before)


if __name__ == "__main__":
    unittest.main()
