"""Real Git factory source epochs; native identities remain fixture observations."""
from pathlib import Path
from contextlib import ExitStack
import unittest
from unittest import mock

import workflow_capacity as capacity
import workflow_factory as factory
import workflow_execution as engine
from test_workflow_source_revision import SourceFixture
from workflow_state import digest, read, write


class FactorySourceTests(SourceFixture):
    def setUp(self):
        import test_workflow_source_revision as fixture_module
        original = fixture_module.prepare_execution
        def activate_before_prepare(run, *args, **kwargs):
            state = read(run / "run.json")
            write(run / "current-state.json", {"state_version": 2, "run_id": run.name,
                  "project_id": state["project_id"], "current_execution": None,
                  "checkpoint_id": "checkpoint-0001", "current_phase": "sdlc-auto-steering",
                  "status": "running", "needs_human": False})
            factory.activate(run, expected_policy=capacity.digest(capacity.policy(run)), session=kwargs["session"])
            return original(run, *args, **kwargs)
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(fixture_module, "prepare_execution", side_effect=activate_before_prepare))
            if self._testMethodName == "test_managed_source_epoch_preserves_exact_outer_lease":
                import workflow_objectives as objectives
                import test_workflow_spec_bootstrap as bootstrap
                from test_workflow_execution import git
                setup, accept = bootstrap.SdlcContractPreparationTests.setUp, objectives.accept
                def managed(fixture):
                    setup(fixture)
                    git(fixture.repo, "switch", "-qc", "factory-source-fixture")
                def select_outer(*args, **kwargs):
                    result = accept(*args, **kwargs)
                    self.fixture.project = Path(read(Path(result["run_dir"]) / "run.json")["project_root"])
                    self.fixture.repo = Path(git(self.fixture.project, "rev-parse", "--show-toplevel"))
                    return result
                stack.enter_context(mock.patch.object(bootstrap.SdlcContractPreparationTests, "setUp", managed))
                stack.enter_context(mock.patch.object(objectives, "accept", side_effect=select_outer))
            super().setUp()

    def start(self, assignment):
        from workflow_objectives import session_hash
        native = "source-fixture-" + assignment["task_id"]
        args = (self.run, assignment["execution_id"], assignment["wave_id"], assignment["task_id"])
        engine.arm_task(*args, assignment["assignment_digest"], next_session_sha256=session_hash(native))
        engine.start_task(*args, assignment["assignment_digest"], native, Path(assignment["scope_cwd"]))
        return native

    def prepare(self):
        proposal = {"schema": "workflow/factory-source-proposal-v1", "execution_id": "SLICE-001",
                    "dispatch_id": self.dispatch["dispatch_id"], "declaration_sha256": digest(read(self.declaration_path))}
        write(self.run / "context/factory-source.json", proposal)
        factory.queue_change(self.run, {"reference": "context/factory-source.json", "sha256": digest(proposal),
                                       "reason": "Correct the admitted omitted conflict status"},
                             expected_epoch=digest(factory.epoch(self.run)), session=self.session)
        return super().prepare()

    def author(self, prepared):
        # The existing fixture author uses the sole canonical publisher. Only
        # the publication checkout and its exact root identity differ here.
        old = self.integration, self.parent, self.basis
        self.integration = Path(prepared["factory_source"]["aggregate_root"])
        self.parent, self.basis = prepared["factory_source"]["aggregate_head"], None
        try:
            super().author(prepared)
        finally:
            self.integration, self.parent, self.basis = old

    def test_source_only_aggregate_then_epoch_and_fresh_plan(self):
        prepared = self.prepare()
        before = prepared["factory_source"]["epoch"]
        product = Path(self.assignment["worktree"]) / "pair.py"
        original = product.read_bytes()
        self.author(prepared)
        git_environment = engine.git_environment
        def fixed_dates(cwd):
            return {**git_environment(cwd), "GIT_AUTHOR_DATE": "2000-01-01T00:00:00+00:00",
                    "GIT_COMMITTER_DATE": "2000-01-01T00:00:00+00:00"}
        # Distinct checkout ownership does not imply distinct commit objects.
        # Equal metadata makes the same-second case deterministic.
        with mock.patch.object(engine, "git_environment", side_effect=fixed_dates):
            sealed = self.seal()
            self.assertEqual(self.seal(), sealed)
        aggregate = Path(prepared["factory_source"]["aggregate_root"])
        self.assertNotEqual(aggregate.resolve(), self.integration.resolve())
        self.assertNotEqual(engine.git(aggregate, ["symbolic-ref", "HEAD"], "aggregate ref"),
                            engine.git(self.integration, ["symbolic-ref", "HEAD"], "integration ref"))
        self.assertEqual(engine.head(aggregate), sealed["factory_aggregate"]["head"])
        self.assertEqual(engine.head(self.integration), sealed["head"])
        self.assertEqual(engine.git(aggregate, ["rev-parse", "HEAD^"], "aggregate parent"),
                         prepared["factory_source"]["aggregate_head"])
        self.assertEqual(engine.git(self.integration, ["rev-parse", "HEAD^"], "integration parent"), self.parent)
        self.assertEqual(engine.git(aggregate, ["rev-parse", "HEAD^{tree}"], "aggregate tree"),
                         engine.git(self.integration, ["rev-parse", "HEAD^{tree}"], "integration tree"))
        self.assertEqual(sealed["head"], sealed["factory_aggregate"]["head"])
        self.assertEqual(product.read_bytes(), original)
        self.assertEqual((aggregate / "docs/contracts/contract.json").read_bytes(),
                         (self.integration / "docs/contracts/contract.json").read_bytes())
        current = factory.binding(self.run, "SLICE-001")
        self.assertEqual(current["generation"], 2)
        self.assertEqual(factory.binding(self.run, "SLICE-001", current=False, reference=digest(before)), before)
        coordinator = engine._load_coordinator(self.run, "SLICE-001")
        with self.assertRaises(engine.ExecutionError):
            engine._factory_admission(self.run, coordinator)
        from test_workflow_source_revision import SourceRevisionTests
        assignment = SourceRevisionTests.replacement(self)
        self.assertEqual(assignment["task_id"], "TASK-002")
        self.assertNotEqual(assignment["basis_sha256"], prepared["basis_sha256"])
        self.assertNotIn("factory_replan_from", engine._load_coordinator(self.run, "SLICE-001"))

    def test_aggregate_commit_cut_replays_without_source_or_worker_pass_transfer(self):
        import workflow_revision
        prepared = self.prepare()
        self.author(prepared)
        original = workflow_revision._git
        def cut(project, *args):
            result = original(project, *args)
            if args[0] == "commit" and str(project) == prepared["factory_source"]["aggregate_root"]:
                raise RuntimeError("after aggregate source commit")
            return result
        with mock.patch.object(workflow_revision, "_git", side_effect=cut), self.assertRaisesRegex(RuntimeError, "aggregate"):
            self.seal()
        self.assertEqual(engine.head(self.integration), self.parent)
        self.assertEqual(factory.epoch(self.run)["number"], 1)
        sealed = self.seal()
        self.assertEqual(self.seal(), sealed)
        self.assertEqual(factory.epoch(self.run)["number"], 2)
        self.assertTrue((self.run / "execution/SLICE-001/waves/WAVE-001.json").exists())
        self.assertEqual(read(self.run / "execution/SLICE-001/waves/WAVE-001.json")["status"], "superseded")

    def test_managed_source_epoch_preserves_exact_outer_lease(self):
        from workflow_interop import validate_contract_lease
        self.assertTrue(read(self.run / "run.json")["automatic_outer"])
        prepared = self.prepare()
        self.author(prepared)
        sealed = self.seal()
        aggregate = Path(prepared["factory_source"]["aggregate_root"])
        self.assertEqual(engine.head(aggregate), sealed["factory_aggregate"]["head"])
        self.assertTrue(engine.clean(aggregate))
        validate_contract_lease(self.run, aggregate, engine.head(aggregate))
        self.assertEqual(self.seal(), sealed)
        self.assertEqual(factory.epoch(self.run)["number"], 2)

    def test_mirror_write_cut_preserves_before_bytes_and_replays(self):
        import project_specs_lib.transaction as transaction
        prepared = self.prepare()
        self.author(prepared)
        contract = self.integration / "docs/contracts/contract.json"
        original_bytes = contract.read_bytes()
        writer = transaction._write_file_at
        def interrupted(directory, name, value, mode):
            if name.endswith(".factory"):
                writer(directory, name, value[:4], mode)
                raise RuntimeError("partial temporary mirror")
            return writer(directory, name, value, mode)
        with mock.patch.object(transaction, "_write_file_at", side_effect=interrupted), self.assertRaisesRegex(RuntimeError, "temporary"):
            self.seal()
        self.assertEqual(contract.read_bytes(), original_bytes)
        sealed = self.seal()
        self.assertEqual(self.seal(), sealed)

    def test_retained_partial_temporary_after_process_death_replays(self):
        import workflow_factory_source as mirror
        import project_specs_lib.transaction as transaction
        prepared = self.prepare()
        self.author(prepared)
        writer, unlink = transaction._write_file_at, mirror.os.unlink
        def interrupted(directory, name, value, mode):
            if name.endswith(".factory"):
                writer(directory, name, value[:4], mode)
                raise RuntimeError("process death after partial temporary write")
            return writer(directory, name, value, mode)
        def no_finally_cleanup(path, **kwargs):
            if str(path).endswith(".factory"):
                return
            return unlink(path, **kwargs)
        # Simulate loss of the finally cleanup, unlike an ordinary exception.
        with mock.patch.object(transaction, "_write_file_at", side_effect=interrupted), \
                mock.patch.object(mirror.os, "unlink", side_effect=no_finally_cleanup), \
                self.assertRaisesRegex(RuntimeError, "process death"):
            self.seal()
        self.assertTrue(list(self.run.rglob("*.factory")))
        sealed = self.seal()
        self.assertEqual(self.seal(), sealed)
        self.assertFalse(list(self.run.rglob("*.factory")))


class UnallocatedRebindTests(unittest.TestCase):
    def fixture(self):
        from test_workflow_factory_candidates import CandidateAdmissionTests
        from project_specs_lib.transaction import publish_spec_pair
        from workflow_objectives import validate_run
        from test_workflow_execution import git
        f = CandidateAdmissionTests.fixture(self)
        run = f.run_dir
        coordinator = engine._load_coordinator(run, "FEAT-001")
        project = Path(coordinator["selected_project_root"])
        before = digest(factory.epoch(run))
        write(run / "context/pair-change.json", {"change": "Clarify unchanged fixture purpose"})
        factory.queue_change(run, {"reference": "context/pair-change.json",
                                  "sha256": digest(read(run / "context/pair-change.json")),
                                  "reason": "Clarify current accepted fixture contract"}, expected_epoch=before, session=f.session)
        import hashlib
        requirements = (project / "docs/requirements.md").read_bytes()
        design = (project / "docs/design.md").read_bytes()
        changed = design.replace(b"#### Design Details\n", b"#### Design Details\n\nThe fixture keeps the current observable behavior.\n")
        publish_spec_pair(project, requirements_candidate=requirements, design_candidate=changed,
                          expected_git_head=engine.head(project), expected_requirements_sha256=hashlib.sha256(requirements).hexdigest(),
                          expected_design_sha256=hashlib.sha256(design).hexdigest(), operation_id="factory-shared-pair",
                          expected_objective_sha256=validate_run(run)[1]["revisions"][-1]["sha256"], expected_basis_sha256=None)
        git(project, "add", "-A")
        git(project, "commit", "-qm", "test: reviewed shared pair")
        selected = factory.advance(run, expected_epoch=before, session=f.session)
        return f, digest(selected)

    def test_binding_before_coordinator_cut_replays_exact_successor(self):
        from workflow_factory_source import rebind_unallocated
        f, epoch = self.fixture()
        advance = factory.advance_binding
        def interrupted(*args):
            advance(*args)
            raise RuntimeError("after binding selection")
        with mock.patch.object(factory, "advance_binding", side_effect=interrupted), self.assertRaisesRegex(RuntimeError, "binding"):
            rebind_unallocated(f.run_dir, "FEAT-001", expected_epoch=epoch, session=f.session)
        value = rebind_unallocated(f.run_dir, "FEAT-001", expected_epoch=epoch, session=f.session)
        self.assertEqual(rebind_unallocated(f.run_dir, "FEAT-001", expected_epoch=epoch, session=f.session), value)
        self.assertEqual(factory.binding(f.run_dir, "FEAT-001")["generation"], 2)
        with self.assertRaises(engine.ExecutionError):
            engine.prepare_wave(f.run_dir, "FEAT-001", "WAVE-001")

    def test_same_parents_wrong_merge_tree_cannot_adopt_epoch(self):
        from workflow_factory_source import rebind_unallocated
        from test_workflow_execution import git
        f, epoch = self.fixture()
        original = engine.git
        def interrupted(repo, args, label):
            if args[0] == "merge":
                raise RuntimeError("before actual baseline merge")
            return original(repo, args, label)
        with mock.patch.object(engine, "git", side_effect=interrupted), self.assertRaisesRegex(RuntimeError, "baseline"):
            rebind_unallocated(f.run_dir, "FEAT-001", expected_epoch=epoch, session=f.session)
        c = engine._load_coordinator(f.run_dir, "FEAT-001")
        candidate = Path(c["integration_worktree"])
        intent = read(f.run_dir / "execution/FEAT-001/epoch-rebindings" / (epoch + ".json"))
        (candidate / "unreviewed.txt").write_text("Wrong tree with the correct two parents\n")
        git(candidate, "add", "-A")
        tree = git(candidate, "write-tree")
        commit = git(candidate, "commit-tree", tree, "-p", intent["candidate_parent"], "-p", intent["aggregate_head"], "-m", "test: forged merge result")
        # This reset is confined to this test's newly created disposable Git tree.
        git(candidate, "reset", "--hard", commit)
        with self.assertRaises(engine.ExecutionError):
            rebind_unallocated(f.run_dir, "FEAT-001", expected_epoch=epoch, session=f.session)
        self.assertEqual(factory.binding(f.run_dir, "FEAT-001", current=False)["generation"], 1)


if __name__ == "__main__":
    unittest.main()
