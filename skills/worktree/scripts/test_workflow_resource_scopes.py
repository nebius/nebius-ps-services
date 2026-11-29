"""Scoped resource proofs with retained inputs and real Git owner transitions.

Native capacity/session observations remain explicit shared fixture stand-ins.
"""
from copy import deepcopy
from pathlib import Path
import hashlib
import json
import re
import tempfile
import unittest

import workflow_execution as engine
import workflow_resource_scopes as scopes
from workflow_state import atomic_bytes, read, write
from workflow_validation import digest
from test_workflow_fixture import seed_readiness, seed_validation


def author_review(run, execution, plan, *, prior=None, source=b"reviewed source fixture\n"):
    """Test-only authoring of retained evidence; not a production publisher."""
    seed_validation(plan)
    tasks = engine.parse_locked_plan(plan.read_text())
    old_tasks = {task.task_id: task for task in engine.parse_locked_plan(prior.read_text())} if prior else {}
    review = {"schema": scopes.SCHEMA, "execution_id": execution,
              "prior_plan": {"path": str(prior.relative_to(run)),
                             "sha256": hashlib.sha256(prior.read_bytes()).hexdigest()} if prior else None,
              **scopes._sidecars(plan), "tasks": {}}
    for task in tasks:
        runtime = scopes.validate_domains(task.conflict_domains)
        if runtime is None:
            continue
        folder = run / "evidence/resource-scopes" / plan.stem / task.task_id
        source_path = folder / "source.txt"
        atomic_bytes(source_path, source)
        evidence = {"schema": scopes.EVIDENCE, "execution_id": execution,
                    "task_id": task.task_id, "task_sha256": engine._task_definition_digest(task),
                    "runtime_id": runtime, "source_only": True,
                    "shared_effects": "canonical-runtime-lease",
                    "source_files": {"README.md": {"path": str(source_path.relative_to(run)),
                                                   "sha256": hashlib.sha256(source).hexdigest()}},
                    "findings": "Fixture review: only declared source edits; actual shared effects require the canonical runtime lease."}
        evidence_path = folder / "review.json"
        write(evidence_path, evidence)
        removed = scopes._removed_globals(old_tasks, [task]).get(task.task_id, set())
        review["tasks"][task.task_id] = {"task_sha256": engine._task_definition_digest(task),
            "runtime_id": runtime, "replaces": sorted(removed), "source_only": True,
            "shared_effects": "canonical-runtime-lease",
            "evidence": [{"path": str(evidence_path.relative_to(run)), "sha256": digest(evidence)}]}
    bind(plan, review)
    return review


def bind(plan, review):
    write(scopes.review_path(plan), review)
    text = re.sub(r"(?m)^- Resource scopes SHA256:.*\n", "", plan.read_text())
    heading, rest = text.split("\n", 1)
    plan.write_text(heading + "\n- Resource scopes SHA256: " + digest(review) + "\n" + rest)


def body(domain="migration:shared; runtime:db:a", claim="a.txt"):
    return ("# FEAT-001 Plan v1\n\n### TASK-001\n\n"
            "- Requirements: none\n- Goal: source-only database change\n- Depends on: none\n"
            f"- Write claims: exact: {claim}\n- Conflict domains: {domain}\n"
            "- Validation: original frozen check\n- Done criteria: exact behavior\n"
            "- Rollback or stop conditions: stop on authority drift\n")


class ResourceScopePureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.run = Path(self.temp.name).resolve()
        (self.run / "plans").mkdir()
        self.prior = self.run / "plans/FEAT-001.plan.v1.md"
        self.prior.write_text(body())
        seed_validation(self.prior)
        self.plan = self.run / "plans/FEAT-001.plan.v2.md"
        self.plan.write_text(self.prior.read_text().replace("Plan v1", "Plan v2")
                             .replace("migration:shared", "resource:database:db:a"))
        self.review = author_review(self.run, "FEAT-001", self.plan, prior=self.prior)

    def verify(self, *, previous=True):
        return scopes.verify(self.run, "FEAT-001", self.plan,
                             engine.parse_locked_plan(self.plan.read_text()),
                             previous_plan=self.prior if previous else None)

    def test_retained_proof_and_canonical_runtime_leave_old_digest_exact(self):
        before = self.prior.read_bytes()
        old = engine.parse_locked_plan(self.prior.read_text())[0]
        old_digest = engine._task_definition_digest(old)
        self.assertEqual(self.verify(), self.review)
        self.assertEqual(self.verify(previous=False), self.review)
        # Historical verification reads frozen source copies, never this mutable tree.
        (self.run / "README.md").write_text("later unrelated product revision\n")
        self.assertEqual(self.verify(previous=False), self.review)
        self.assertEqual(self.prior.read_bytes(), before)
        self.assertEqual(engine._task_definition_digest(old), old_digest)
        other = engine.parse_locked_plan(body("runtime:other", "b.txt"))[0]
        scoped = engine.parse_locked_plan(self.plan.read_text())[0]
        self.assertTrue(engine.tasks_conflict(old, other))
        self.assertFalse(engine.tasks_conflict(scoped, other))
        self.assertTrue(engine.tasks_conflict(scoped, engine.parse_locked_plan(body("runtime:db:a", "b.txt"))[0]))

    def test_missing_review_omission_and_unexplained_relabel_deny(self):
        scopes.review_path(self.plan).unlink()
        with self.assertRaises(engine.ExecutionError):
            self.verify()
        for domain in ("runtime:db:a", "database:renamed; runtime:db:a", "code:renamed; runtime:db:a"):
            self.plan.write_text(body(domain).replace("Plan v1", "Plan v2"))
            with self.subTest(domain=domain), self.assertRaisesRegex(engine.ExecutionError, "singleton removal"):
                self.verify()

    def test_runtime_grammar_requires_full_exact_identity(self):
        for domains in ("resource:database:db:a; runtime:db", "resource:database:DB; runtime:DB",
                        "resource:database:a/b; runtime:a/b", "resource:database:" + "a" * 129 + "; runtime:" + "a" * 129,
                        "resource:kubernetes:a; runtime:a", "resource:database:a; resource:database:b; runtime:a; runtime:b"):
            with self.subTest(domains=domains), self.assertRaises(engine.ExecutionError):
                engine.parse_locked_plan(body(domains))
        exact = "a" * 128
        self.assertEqual(scopes.validate_domains(("resource:database:" + exact, "runtime:" + exact)), exact)

    def test_foreign_predecessor_changed_obligations_and_sidecars_deny(self):
        original = self.plan.read_text()
        for old, new in (("exact: a.txt", "exact: changed.txt"), ("exact behavior", "weakened behavior"),
                         ("runtime:db:a", "runtime:db:a; code:extra")):
            self.plan.write_text(original.replace(old, new))
            author_review(self.run, "FEAT-001", self.plan, prior=self.prior)
            with self.subTest(field=old), self.assertRaises(engine.ExecutionError):
                self.verify()
        self.plan.write_text(original)
        author_review(self.run, "FEAT-001", self.plan, prior=self.prior)
        foreign = self.run / "plans/foreign.md"
        foreign.write_bytes(self.prior.read_bytes())
        with self.assertRaisesRegex(engine.ExecutionError, "selected plan"):
            scopes.verify(self.run, "FEAT-001", self.plan, engine.parse_locked_plan(original), previous_plan=foreign)
        from workflow_validation import plan_path
        value = read(plan_path(self.plan))
        value["wave_checks"][0]["argv"].append("changed")
        write(plan_path(self.plan), value)
        author_review(self.run, "FEAT-001", self.plan, prior=self.prior)
        with self.assertRaisesRegex(engine.ExecutionError, "frozen acceptance"):
            self.verify()

    def test_evidence_identity_path_bytes_and_authority_negatives(self):
        original = deepcopy(self.review)
        row = original["tasks"]["TASK-001"]
        evidence_path = self.run / row["evidence"][0]["path"]
        evidence = read(evidence_path)
        for key, value in (("source_only", False), ("shared_effects", "direct"),
                           ("task_sha256", "f" * 64), ("runtime_id", "foreign"), ("source_files", {})):
            altered = {**evidence, key: value}
            write(evidence_path, altered)
            updated = deepcopy(original)
            updated["tasks"]["TASK-001"]["evidence"][0]["sha256"] = digest(altered)
            bind(self.plan, updated)
            with self.subTest(key=key), self.assertRaises(engine.ExecutionError):
                self.verify()
        write(evidence_path, evidence)
        bind(self.plan, original)
        copy_path = self.run / evidence["source_files"]["README.md"]["path"]
        atomic_bytes(copy_path, b"changed source\n")
        with self.assertRaisesRegex(engine.ExecutionError, "source bytes changed"):
            self.verify()
        atomic_bytes(copy_path, b"reviewed source fixture\n")
        copied = copy_path.read_bytes()
        copy_path.unlink()
        copy_path.symlink_to(self.prior)
        with self.assertRaises(engine.ExecutionError):
            self.verify()
        copy_path.unlink()
        atomic_bytes(copy_path, copied)
        updated = deepcopy(original)
        updated["tasks"]["TASK-001"]["evidence"][0]["path"] = "evidence/../plans/foreign.json"
        bind(self.plan, updated)
        with self.assertRaises(engine.ExecutionError):
            self.verify()

    def test_other_global_domains_cannot_be_removed(self):
        for domain in ("external:remote", "terraform:state", "kubernetes:cluster", "publication:release"):
            self.prior.write_text(body(domain + "; runtime:db:a"))
            self.plan.write_text(body("resource:database:db:a; runtime:db:a").replace("Plan v1", "Plan v2"))
            author_review(self.run, "FEAT-001", self.plan, prior=self.prior)
            with self.subTest(domain=domain), self.assertRaisesRegex(engine.ExecutionError, "replacement domains"):
                self.verify()

    def test_follow_on_plan_adds_checks_without_changing_scoped_history(self):
        third = self.run / "plans/FEAT-001.plan.v3.md"
        added = body("runtime:later", "later.txt").split("### TASK-001", 1)[1]
        third.write_text(self.plan.read_text().replace("Plan v2", "Plan v3") + "\n### TASK-002" + added)
        review = author_review(self.run, "FEAT-001", third, prior=self.plan)
        self.assertEqual(scopes.verify(self.run, "FEAT-001", third,
                         engine.parse_locked_plan(third.read_text()), previous_plan=self.plan), review)

    def test_review_coverage_digest_and_bounded_copy_negatives(self):
        for change in (lambda review: review.update(execution_id="FEAT-002"),
                       lambda review: review["tasks"].update({"TASK-002": review["tasks"]["TASK-001"]}),
                       lambda review: review["tasks"]["TASK-001"].update(replaces=[])):
            review = deepcopy(self.review)
            change(review)
            bind(self.plan, review)
            with self.subTest(review=review["execution_id"]), self.assertRaises(engine.ExecutionError):
                self.verify()
        bind(self.plan, self.review)
        review = deepcopy(self.review)
        review["tasks"]["TASK-001"]["source_only"] = False
        write(scopes.review_path(self.plan), review)
        with self.assertRaisesRegex(engine.ExecutionError, "identity"):
            self.verify()
        bind(self.plan, self.review)
        evidence_path = self.run / self.review["tasks"]["TASK-001"]["evidence"][0]["path"]
        source_path = self.run / read(evidence_path)["source_files"]["README.md"]["path"]
        with source_path.open("wb") as handle:
            handle.truncate(scopes.MAX_BYTES + 1)
        with self.assertRaisesRegex(engine.ExecutionError, "oversized"):
            self.verify()

    def test_existing_scoped_resource_cannot_be_silently_removed(self):
        third = self.run / "plans/FEAT-001.plan.v3.md"
        for domain in ("code:independent", "runtime:db:a"):
            third.write_text(body(domain).replace("Plan v1", "Plan v3"))
            seed_validation(third)
            with self.subTest(domain=domain), self.assertRaisesRegex(engine.ExecutionError, "scoped.*removed"):
                scopes.verify(self.run, "FEAT-001", third,
                              engine.parse_locked_plan(third.read_text()), previous_plan=self.plan)

    def test_hash_matching_nonobject_json_is_a_structured_denial(self):
        original_plan = self.plan.read_text()
        for value in (None, [], 7, "malformed"):
            atomic_bytes(scopes.review_path(self.plan), (json.dumps(value) + "\n").encode())
            self.plan.write_text(re.sub(r"(?m)^- Resource scopes SHA256:.*$",
                                       "- Resource scopes SHA256: " + digest(value), original_plan))
            with self.subTest(value=value), self.assertRaises(engine.ExecutionError) as observed:
                self.verify()
            self.assertEqual(observed.exception.code, "RESOURCE_SCOPE_INVALID")
        evidence_path = self.run / self.review["tasks"]["TASK-001"]["evidence"][0]["path"]
        review = deepcopy(self.review)
        review["tasks"]["TASK-001"]["evidence"][0]["sha256"] = digest([])
        atomic_bytes(evidence_path, b"[]\n")
        bind(self.plan, review)
        with self.assertRaises(engine.ExecutionError) as observed:
            self.verify()
        self.assertEqual(observed.exception.code, "RESOURCE_SCOPE_INVALID")


class ResourceScopeGitTests(unittest.TestCase):
    def fixture(self):
        from test_workflow_contracts import DirectExecutionTests
        import workflow_capacity as capacity
        from workflow_factory import activate
        fixture = DirectExecutionTests()
        fixture.workflow_owner = "agentic-sdlc"
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.addCleanup(fixture.tearDown)
        run = read(fixture.run_dir / "run.json")
        write(fixture.run_dir / "current-state.json", {"state_version": 2, "run_id": fixture.run_dir.name,
              "project_id": run["project_id"], "current_execution": None, "checkpoint_id": "checkpoint-0001",
              "current_phase": "sdlc-auto-steering", "status": "running", "needs_human": False})
        activate(fixture.run_dir, expected_policy=capacity.digest(capacity.policy(fixture.run_dir)), session=fixture.session)
        fixture.plan.write_text(fixture.plan.read_text().replace("runtime:test-a", "migration:shared; runtime:test-a"))
        return fixture

    def future(self, fixture):
        plan = fixture.plan.with_name("FEAT-001.plan.v2.md")
        plan.write_text(fixture.plan.read_text().replace("Plan v1", "Plan v2")
                        .replace("migration:shared", "resource:database:test-a"))
        plan.with_suffix(".md.lock").write_text("locked\n")
        author_review(fixture.run_dir, "FEAT-001", plan, prior=fixture.plan,
                      source=(fixture.project / "README.md").read_bytes())
        return plan

    def test_resource_free_replan_allows_overlap_and_retains_allocated_history(self):
        from test_workflow_factory_candidates import CandidateAdmissionTests
        from test_workflow_fixture import prepare_execution, replan_future
        from test_workflow_execution import capacity_fixture
        import workflow_task_claims as claims
        fixture = self.fixture()
        fixture.prepare()
        old = fixture.plan.read_bytes()
        plan = self.future(fixture)
        result = replan_future(fixture.run_dir, "FEAT-001", plan, 4, session=fixture.session)
        self.assertEqual(result["plan_path"], str(plan))
        self.assertEqual(fixture.plan.read_bytes(), old)
        omitted = plan.with_name("FEAT-001.plan.omitted.md")
        omitted.write_text(re.sub(r"(?m)^- Resource scopes SHA256:.*\n", "", plan.read_text())
                           .replace("Plan v2", "Plan v3")
                           .replace("resource:database:test-a; runtime:test-a", "code:independent"))
        omitted.with_suffix(".md.lock").write_text("locked\n")
        protected = [engine.coordinator_path(fixture.run_dir, "FEAT-001"),
                     fixture.run_dir / "objective-impact/execution/FEAT-001.json",
                     engine.task_path(fixture.run_dir, "FEAT-001", "WAVE-001", "TASK-001")]
        before = {path: path.read_bytes() for path in protected}
        with self.assertRaisesRegex(engine.ExecutionError, "scoped.*removed"):
            replan_future(fixture.run_dir, "FEAT-001", omitted, 4, session=fixture.session)
        self.assertEqual({path: path.read_bytes() for path in protected}, before)
        # Follow-on append uses the ordinary quiescent, resource-free boundary.
        follow_on = plan.with_name("FEAT-001.plan.v3.md")
        extra = body("runtime:later", "later.txt").split("### TASK-001", 1)[1]
        extra = extra.replace("Depends on: none", "Depends on: TASK-003")
        follow_on.write_text(plan.read_text().replace("Plan v2", "Plan v3") + "\n### TASK-004" + extra)
        follow_on.with_suffix(".md.lock").write_text("locked\n")
        author_review(fixture.run_dir, "FEAT-001", follow_on, prior=plan)
        continued = replan_future(fixture.run_dir, "FEAT-001", follow_on, 4, session=fixture.session)
        self.assertEqual(continued["plan_path"], str(follow_on))
        write(fixture.run_dir / "host-capacity.json", capacity_fixture(fixture.run_dir, 4))
        first = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        self.assertGreaterEqual(len(first), 2)
        retained = {engine.assignment_path(fixture.run_dir, "FEAT-001", "WAVE-001", a["task_id"]): a for a in first}
        retained = {path: path.read_bytes() for path in retained}
        peer = CandidateAdmissionTests.next_plan(self, fixture, "x.txt")
        peer.write_text(peer.read_text().replace("migration:shared; runtime:independent",
                                               "resource:database:independent; runtime:independent"))
        author_review(fixture.run_dir, "FEAT-002", peer, source=(fixture.project / "README.md").read_bytes())
        seed_readiness(fixture.run_dir, "FEAT-002", peer, session=fixture.session)
        prepare_execution(fixture.run_dir, fixture.project, "FEAT-002", peer, 4, session=fixture.session)
        engine.seal_tdd_base(fixture.run_dir, "FEAT-002", "test: independent fixture base")
        second = engine.prepare_wave(fixture.run_dir, "FEAT-002", "WAVE-001")
        self.assertEqual(len(second), 1)
        claims.require_writer(fixture.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        claims.require_writer(fixture.run_dir, "FEAT-002", "WAVE-001", "TASK-001")
        self.assertEqual({path: path.read_bytes() for path in retained}, retained)
        # An already allocated peer's historical proof must still be intact
        # before its narrowed claim can participate in any overlap decision.
        peer_review = read(scopes.review_path(peer))
        peer_evidence = read(fixture.run_dir / peer_review["tasks"]["TASK-001"]["evidence"][0]["path"])
        peer_copy = fixture.run_dir / peer_evidence["source_files"]["README.md"]["path"]
        peer_bytes = peer_copy.read_bytes()
        atomic_bytes(peer_copy, b"changed peer isolation source\n")
        with self.assertRaisesRegex(engine.ExecutionError, "resource isolation source"):
            claims.inventory(fixture.run_dir)
        self.assertEqual({path: path.read_bytes() for path in retained}, retained)
        atomic_bytes(peer_copy, peer_bytes)
        self.assertTrue(claims.inventory(fixture.run_dir)[1])
        # A new valid proof cannot change the definition of an allocated task.
        third = plan.with_name("FEAT-001.plan.v4.md")
        third.write_text(follow_on.read_text().replace("Plan v3", "Plan v4")
                         .replace("runtime:test-b", "resource:database:test-b; runtime:test-b"))
        third.with_suffix(".md.lock").write_text("locked\n")
        author_review(fixture.run_dir, "FEAT-001", third, prior=follow_on)
        with self.assertRaisesRegex(engine.ExecutionError, "completed or active task definition"):
            replan_future(fixture.run_dir, "FEAT-001", third, 4, session=fixture.session)
        self.assertEqual({path: path.read_bytes() for path in retained}, retained)
        self.assertEqual(engine._load_coordinator(fixture.run_dir, "FEAT-001")["plan_path"], str(follow_on))

    def test_prepare_and_same_plan_drift_deny_before_effects(self):
        from test_workflow_fixture import prepare_execution, replan_future
        fixture = self.fixture()
        plan = self.future(fixture)
        review = read(scopes.review_path(plan))
        review["tasks"]["TASK-001"]["source_only"] = False
        bind(plan, review)
        with self.assertRaises(engine.ExecutionError):
            prepare_execution(fixture.run_dir, fixture.project, "FEAT-001", plan, 4, session=fixture.session)
        self.assertFalse((fixture.run_dir / "prepared-bases/FEAT-001.json").exists())
        self.assertFalse(engine.coordinator_path(fixture.run_dir, "FEAT-001").exists())
        author_review(fixture.run_dir, "FEAT-001", plan, prior=fixture.plan)
        prepare_execution(fixture.run_dir, fixture.project, "FEAT-001", plan, 4, session=fixture.session)
        before = engine.coordinator_path(fixture.run_dir, "FEAT-001").read_bytes()
        basis = (fixture.run_dir / "objective-impact/execution/FEAT-001.json").read_bytes()
        evidence = read(scopes.review_path(plan))["tasks"]["TASK-001"]["evidence"][0]
        write(fixture.run_dir / evidence["path"], {"schema": "changed"})
        with self.assertRaises(engine.ExecutionError):
            replan_future(fixture.run_dir, "FEAT-001", plan, 4, session=fixture.session)
        self.assertEqual(engine.coordinator_path(fixture.run_dir, "FEAT-001").read_bytes(), before)
        self.assertEqual((fixture.run_dir / "objective-impact/execution/FEAT-001.json").read_bytes(), basis)

    def test_allocation_rechecks_frozen_review_and_source_after_replan(self):
        from test_workflow_fixture import replan_future
        fixture = self.fixture()
        fixture.prepare()
        plan = self.future(fixture)
        replan_future(fixture.run_dir, "FEAT-001", plan, 4, session=fixture.session)
        original_review = read(scopes.review_path(plan))
        evidence_path = fixture.run_dir / original_review["tasks"]["TASK-001"]["evidence"][0]["path"]
        evidence = read(evidence_path)
        source = fixture.run_dir / evidence["source_files"]["README.md"]["path"]
        original_source = source.read_bytes()
        protected = [engine.coordinator_path(fixture.run_dir, "FEAT-001"),
                     fixture.run_dir / "objective-impact/execution/FEAT-001.json",
                     engine.wave_path(fixture.run_dir, "FEAT-001", "WAVE-001"),
                     engine.task_path(fixture.run_dir, "FEAT-001", "WAVE-001", "TASK-001")]
        before = {path: path.read_bytes() for path in protected}
        atomic_bytes(source, b"changed retained source\n")
        with self.assertRaisesRegex(engine.ExecutionError, "resource isolation source"):
            engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        self.assertEqual({path: path.read_bytes() for path in protected}, before)
        self.assertFalse(engine.assignment_path(fixture.run_dir, "FEAT-001", "WAVE-001", "TASK-001").exists())
        atomic_bytes(source, original_source)
        write(scopes.review_path(plan), {**original_review, "execution_id": "FEAT-002"})
        with self.assertRaisesRegex(engine.ExecutionError, "resource review identity"):
            engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        self.assertEqual({path: path.read_bytes() for path in protected}, before)


if __name__ == "__main__":
    unittest.main()
