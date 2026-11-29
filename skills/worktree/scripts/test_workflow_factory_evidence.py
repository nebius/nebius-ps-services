"""Real Git/producer qualification; native identity and capacity are fixtures."""
from pathlib import Path
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_factory as factory
import workflow_factory_evidence as owner
from workflow_state import digest, read, write


class EvidenceDeltaTests(unittest.TestCase):
    def test_only_existing_evidence_prose_may_change(self):
        from test_project_specs_transaction import REQUIREMENTS, DESIGN
        pair = {"requirements": REQUIREMENTS.encode(), "design": DESIGN.encode()}
        updated = {**pair, "design": pair["design"].replace(b"Not implemented yet.", b"Implemented at reviewed revision.")}
        owner.evidence_delta(pair, updated, ["FEAT-001"])
        for changed in (
            {**updated, "requirements": pair["requirements"] + b"\n"},
            {**updated, "design": updated["design"].replace(b"status=ready", b"status=implemented")},
            {**updated, "design": updated["design"].replace(b"<!-- /FEATURE: FEAT-001 -->", b"")},
            {**updated, "design": updated["design"].replace(b"Implemented at reviewed revision.", b"#### New contract\nRequired.")},
        ):
            with self.subTest(changed=owner._hashes(changed)):
                with self.assertRaises(engine.ExecutionError):
                    owner.evidence_delta(pair, changed, ["FEAT-001"])
        with self.assertRaises(engine.ExecutionError):
            owner.evidence_delta(pair, updated, ["FEAT-999"])


class FactoryEvidenceTests(unittest.TestCase):
    def fixture(self):
        from test_workflow_factory_candidates import CandidateAdmissionTests
        from test_workflow_fixture import prepare_execution, seed_readiness
        helper = CandidateAdmissionTests()
        self.addCleanup(helper.doCleanups)
        fixture = helper.fixture()
        plan = helper.next_plan(fixture)
        seed_readiness(fixture.run_dir, "FEAT-002", plan, session=fixture.session)
        prepare_execution(fixture.run_dir, fixture.project, "FEAT-002", plan, 4, session=fixture.session)
        engine.seal_tdd_base(fixture.run_dir, "FEAT-002", "test: second candidate TDD base")
        return fixture

    def finish_candidate(self, fixture, execution):
        from workflow_objectives import session_hash
        from workflow_worker_results import ingest_result
        from test_workflow_fixture import complete_wave
        run, wave = fixture.run_dir, "WAVE-001"
        pending = engine.prepare_wave(run, execution, wave)
        while pending:
            for assignment in pending:
                task = assignment["task_id"]
                native = "synthetic-" + execution + "-" + task
                engine.arm_task(run, execution, wave, task, assignment["assignment_digest"],
                                next_session_sha256=session_hash(native))
                engine.start_task(run, execution, wave, task, assignment["assignment_digest"],
                                  native, Path(assignment["scope_cwd"]))
                (Path(assignment["worktree"]) / assignment["write_claims"][0]["path"]).write_text(task + "\n")
                state = read(engine.task_path(run, execution, wave, task))
                termination = run / "execution" / execution / "terminations" / (task + ".json")
                write(termination, {"schema": "workflow/worker-termination-v1",
                      "assignment_digest": assignment["assignment_digest"],
                      "worker_session_hash": state["worker_session_hash"], "status": "terminated",
                      "observer_session_hash": session_hash(fixture.session),
                      "native_handle": "synthetic-native-observer", "observation": "synthetic observed exit"})
                receipt = ingest_result(run, execution, wave, task, {
                    "task_id": task, "assignment_digest": assignment["assignment_digest"],
                    "status": "implemented", "summary": "fixture identifier written", "decisions": [],
                    "open_risks": [], "spec_gaps": [], "validation": "identifier checked",
                    "review": "bounded fixture reviewed"}, termination, fixture.session)
                engine.finish_task(run, execution, wave, task, Path(receipt["receipt_path"]),
                                   "test: " + execution + " " + task, termination=termination,
                                   session_identity=fixture.session)
                engine.admit_task(run, execution, wave, task, termination)
            pending = engine.refill_wave(run, execution, wave)
        engine.integrate_wave(run, execution, wave)
        complete_wave(run, execution, wave, "synthetic original producer check", session=fixture.session)

    def candidate(self, fixture):
        run = fixture.run_dir
        before = owner._pair(fixture.project)
        after = {**before, "design": before["design"].replace(
            b"Not implemented yet.", b"Synthetic local implementation passed its original checks.")}
        refs = {}
        for key, raw in after.items():
            path = run / "context" / ("candidate-" + key + ".md")
            path.parent.mkdir(exist_ok=True, mode=0o700)
            path.write_bytes(raw)
            path.chmod(0o600)
            refs[key] = {"path": path.relative_to(run).as_posix(), "sha256": owner._hashes(after)[key]}
        review = run / "context/evidence-review.json"
        write(review, {"schema": "synthetic-review-v1", "evidence_only": True})
        import hashlib
        return {"features": ["FEAT-001"], "pair": refs,
                "review": {"path": review.relative_to(run).as_posix(), "sha256": hashlib.sha256(review.read_bytes()).hexdigest()}}

    def test_two_completed_candidates_preserve_history_and_replay_partial_effects(self):
        from workflow_factory_source import rebind_unallocated
        from project_specs_lib.transaction import publish_spec_pair
        from workflow_revision import _git
        fixture = self.fixture()
        run, session = fixture.run_dir, fixture.session
        candidate = self.candidate(fixture)
        old_epoch = digest(factory.epoch(run))
        with self.assertRaises(engine.ExecutionError):
            owner.prepare(run, candidate, expected_epoch=old_epoch, session=session)
        self.assertIsNone(factory.pending(run))
        for execution in ("FEAT-001", "FEAT-002"):
            self.finish_candidate(fixture, execution)
            with self.assertRaisesRegex(engine.ExecutionError, "only unallocated"):
                rebind_unallocated(run, execution, expected_epoch=old_epoch, session=session)
        histories = {x: owner._inventory(run, x, engine._load_coordinator(run, x)) for x in ("FEAT-001", "FEAT-002")}
        prepared = owner.prepare(run, candidate, expected_epoch=old_epoch, session=session)
        self.assertEqual(prepared, owner.prepare(run, candidate, expected_epoch=old_epoch, session=session))
        identity = prepared["transaction"]
        intent = read(owner._directory(run, identity) / "intent.json")
        self.assertEqual(set(intent["cohort"]), {"FEAT-001", "FEAT-002"})
        pair = owner._references(run, candidate)
        publish_spec_pair(fixture.project, requirements_candidate=pair["requirements"], design_candidate=pair["design"],
                          expected_git_head=prepared["expected_git_head"],
                          expected_requirements_sha256=prepared["before"]["requirements"],
                          expected_design_sha256=prepared["before"]["design"], operation_id="evidence-fixture",
                          expected_objective_sha256=prepared["objective_sha256"], expected_basis_sha256=None)
        args = (run, identity, "evidence-fixture", "docs: reconcile synthetic evidence")
        # A clean peer drift must be rejected before the aggregate commit/epoch.
        peer = Path(engine._load_coordinator(run, "FEAT-002")["integration_worktree"])
        peer_parent = engine.head(peer)
        (peer / "foreign.txt").write_text("unrelated candidate drift\n")
        _git(peer, "add", "-A")
        _git(peer, "commit", "-m", "test: clean peer drift")
        with self.assertRaisesRegex(engine.ExecutionError, "parent or binding changed"):
            owner.adopt(*args, session=session)
        self.assertEqual(engine.head(fixture.project), prepared["expected_git_head"])
        self.assertEqual(digest(factory.epoch(run)), old_epoch)
        # Exact task-owned synthetic checkout only; no caller checkout is reset.
        _git(peer, "reset", "--hard", peer_parent)
        # A process can die immediately after the real aggregate commit.
        def committed(root, *arguments):
            result = _git(root, *arguments)
            if arguments[0] == "commit":
                raise RuntimeError("synthetic death after commit")
            return result
        with mock.patch("workflow_revision._git", side_effect=committed):
            with self.assertRaisesRegex(RuntimeError, "after commit"):
                owner.adopt(*args, session=session)
        aggregate = engine.head(fixture.project)
        self.assertNotEqual(aggregate, prepared["expected_git_head"])
        merge = engine.git
        def merged(root, arguments, description):
            value = merge(root, arguments, description)
            if arguments[0] == "merge":
                raise RuntimeError("synthetic death after merge")
            return value
        with mock.patch.object(engine, "git", side_effect=merged):
            with self.assertRaisesRegex(RuntimeError, "after merge"):
                owner.adopt(*args, session=session)
        # Reconcile a second interruption after the real append-only binding.
        advance = factory.advance_binding
        def rebound(*arguments):
            advance(*arguments)
            raise RuntimeError("synthetic death after binding")
        with mock.patch.object(factory, "advance_binding", side_effect=rebound):
            with self.assertRaisesRegex(RuntimeError, "after binding"):
                owner.adopt(*args, session=session)
        result = owner.adopt(*args, session=session)
        self.assertEqual(result, owner.adopt(*args, session=session))
        self.assertEqual(engine.head(fixture.project), aggregate)
        self.assertTrue(result["requires_fresh_settlement_and_validation"])
        for execution, transition in result["candidates"].items():
            coordinator = engine._load_coordinator(run, execution)
            self.assertEqual(owner._inventory(run, execution, coordinator), histories[execution])
            self.assertEqual(coordinator["integration_head"], transition["candidate_head"])
            self.assertEqual(factory.binding(run, execution)["generation"], 2)
            self.assertNotIn("factory_replan_from", coordinator)
        with self.assertRaises(engine.ExecutionError):
            owner.adopt(run, identity, "evidence-fixture", "different message", session=session)
        # New source evidence still cannot satisfy the old basis/candidate gate.
        from workflow_candidate import target
        from workflow_impact import ObjectiveImpactError
        with self.assertRaises((engine.ExecutionError, ObjectiveImpactError)):
            target(run, "FEAT-001", engine._load_coordinator(run, "FEAT-001"))
        # Ordinary semantic settlement and real fresh validation now succeed.
        from workflow_refinement import refinement, settle
        from project_specs_lib.impact import statement_inventory
        import workflow_impact as impact
        value = refinement(run)
        claim = {key: value[key] for key in ("objective_id", "revision", "intent_sha256")}
        claim.update(schema=impact.CLAIM_SCHEMA, declared_effects=[], declared_plan_action="retain_plan",
                     dispositions=[{"statement": item["key"], "disposition": "non_contract",
                                    "requirements": [], "design": [], "effects": [],
                                    "reason": "workflow_directive"}
                                   for item in statement_inventory(value["extracted"])])
        self.assertEqual(settle(run, claim)["plan_action"], "retain_plan")
        from test_workflow_fixture import replan_future
        from workflow_validation import produce
        for execution in result["candidates"]:
            coordinator = engine._load_coordinator(run, execution)
            replan_future(run, execution, Path(coordinator["plan_path"]), None, session=session)
            proof = produce(run, execution, None, session=session)
            self.assertTrue(all(item["outcome"] == "passed" for item in read(Path(proof["receipt_path"]))["outcomes"]))
            for name, sha in histories[execution].items():
                if name.startswith("objective-impact/execution/"):
                    continue
                import hashlib
                self.assertEqual(hashlib.sha256((run / name).read_bytes()).hexdigest(), sha)


if __name__ == "__main__":
    unittest.main()
